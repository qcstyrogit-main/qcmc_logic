"""Shared V2 count rules. No database writes or legacy API replacement.

Quantities are unsigned input magnitudes; DEDUCT determines the sign.
Identity is stock-UOM item/location/batch/tag. Serialized items are rejected
until individual serial ownership and transfer semantics are implemented.
"""
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID
import hashlib
import json

from qcmc_logic.inventory_balance_v2 import quantity


@dataclass(frozen=True)
class CountIdentity:
    item: str
    warehouse: str
    location: str
    batch: str = ""
    tag: str = ""

    def __post_init__(self):
        for field in ("item","warehouse","location","batch","tag"):
            value = getattr(self,field)
            if not isinstance(value,str):
                raise ValueError("Invalid count identity")
            value = value.strip()
            if field in ("item","warehouse","location") and not value:
                raise ValueError("Incomplete count identity")
            object.__setattr__(self,field,value)


def normalize_event(raw, *, stock_uom, factors, whole_stock=False, whole_input=False):
    """Server-supplied factors only. Input quantity and factor retained for audit."""
    try:
        event_id=str(UUID(str(raw["event_id"])))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Valid event UUID required") from exc
    action=raw.get("action")
    source=raw.get("source")
    if action not in ("ADD","DEDUCT","RECOUNT"):
        raise ValueError("Unsupported count action")
    if source not in ("Scanner","Manual","Excel"):
        raise ValueError("Unsupported count source")
    uom=raw.get("uom")
    if not uom or uom not in factors:
        raise ValueError("Unconfigured UOM")
    factor=quantity(factors[uom])
    amount=quantity(raw.get("quantity"))
    expected=quantity(raw.get("expected_previous"))
    if factor<=0 or (uom==stock_uom and factor!=1):
        raise ValueError("Invalid configured conversion factor")
    if amount<0 or expected<0 or (action!="RECOUNT" and amount==0):
        raise ValueError("Invalid count quantity")
    if whole_input and amount!=amount.to_integral_value():
        raise ValueError("Input UOM requires whole numbers")
    stock=amount*factor
    if whole_stock and stock!=stock.to_integral_value():
        raise ValueError("Stock UOM requires whole numbers")
    reason=raw.get("reason") or ""
    if not isinstance(reason,str):
        raise ValueError("Invalid reason")
    if action=="RECOUNT" and not reason.strip():
        raise ValueError("RECOUNT requires a reason")
    result={"event_id":event_id,"action":action,"source":source,"input_uom":uom,
            "input_qty":str(amount),"conversion_factor":str(factor),
            "stock_uom":stock_uom,"stock_qty":str(stock),
            "expected_previous":str(expected),"reason":reason.strip()}
    capture=raw.get("package_capture")
    if capture is not None:
        if source!="Scanner" or not isinstance(capture,dict):
            raise ValueError("Invalid scanner package capture")
        barcode=capture.get("raw_barcode")
        if not isinstance(barcode,str) or len(barcode)>1000:
            raise ValueError("Invalid packing label")
        parts=[p.strip() for p in barcode.split(";")]
        if not 3<=len(parts)<=5 or not parts[0] or parts[2]!=uom:
            raise ValueError("Packing label UOM or identity mismatch")
        label_qty=quantity(parts[1])
        packs=quantity(capture.get("pack_count"))
        loose=quantity(capture.get("loose_quantity"))
        if label_qty<=0 or packs<0 or packs!=packs.to_integral_value() or loose<0:
            raise ValueError("Invalid pack breakdown")
        if label_qty*packs+loose!=amount:
            raise ValueError("Packing breakdown does not match count quantity")
        result["package_capture"]={"raw_barcode":barcode,"pack_count":str(packs),
                                   "loose_quantity":str(loose),"label_quantity":str(label_qty)}
    return result


def apply_event(previous, event):
    before=quantity(previous)
    expected=quantity(event["expected_previous"])
    if before!=expected:
        raise ValueError("Count changed; refresh before retry")
    amount=quantity(event["stock_qty"])
    action=event["action"]
    if action=="ADD":
        after=before+amount
    elif action=="DEDUCT":
        after=before-amount
    elif action=="RECOUNT":
        after=amount
    else:
        raise ValueError("Unsupported count action")
    if after<0:
        raise ValueError("Count cannot become negative")
    return {"previous":str(before),"current":str(after),"delta":str(after-before)}


def fingerprint(identity,event):
    data={"identity":identity.__dict__,"event":event}
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def apply_batch(events, balances, history, scope):
    """Pure all-or-nothing replay. History is per reconciliation; no caller mutation.

    Tags are unique across the entire reconciliation in V2. Tagged and untagged
    counts at the same item/location/batch cannot be mixed to avoid double count.
    A caller must persist results under the reconciliation mutex.
    """
    working=dict(balances)
    recorded=dict(history)
    outcomes=[]
    owners={}
    styles={}
    def register(identity):
        base=(identity.item,identity.warehouse,identity.location,identity.batch)
        tagged=bool(identity.tag)
        if base in styles and styles[base]!=tagged:
            raise ValueError("Tagged and untagged counts cannot be mixed")
        styles[base]=tagged
        if identity.tag:
            tag=identity.tag.casefold()
            if tag in owners and owners[tag]!=identity:
                raise ValueError("Inventory tag already assigned")
            owners[tag]=identity
    for identity in working:
        register(identity)
    for identity,event in events:
        if not scope.covers(identity.warehouse,identity.item,identity.location):
            raise ValueError("Count outside approved scope")
        key=event["event_id"]
        digest=fingerprint(identity,event)
        if key in recorded:
            old=recorded[key]
            if old["fingerprint"]!=digest:
                raise ValueError("Event ID reused with different content")
            outcomes.append({**old,"replayed":True})
            continue
        register(identity)
        result=apply_event(working.get(identity,Decimal(0)),event)
        working[identity]=quantity(result["current"])
        outcome={**result,"event_id":key,"fingerprint":digest}
        recorded[key]=outcome
        outcomes.append({**outcome,"replayed":False})
    return working,recorded,outcomes


def corrected_count(original, correction, reason=None):
    """Blank means no correction. Every numeric zero representation is explicit."""
    initial=quantity(original)
    if initial<0:
        raise ValueError("Negative original count")
    if correction is None or (isinstance(correction,str) and not correction.strip()):
        return initial
    corrected=quantity(correction)
    if corrected<0:
        raise ValueError("Negative correction")
    if not isinstance(reason,str) or not reason.strip():
        raise ValueError("Correction requires reason")
    return corrected
