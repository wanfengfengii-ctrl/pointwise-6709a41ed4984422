from dataclasses import dataclass

from cuts.events import ClampEvent
from cuts.orders import PRE_CUT, CutOrder


@dataclass(frozen=True)
class CutEvidence:
    cut_mark: str | None
    kept_mark: str | None
    clamp: int | None
    witness: ClampEvent | None
    blocker: str | None


@dataclass(frozen=True)
class CutStatus:
    order: CutOrder
    events: tuple[ClampEvent, ...]
    current_clamp: int | None
    actual_cut: ClampEvent | None
    cut_correct: bool
    can_cut: bool
    can_sign: bool
    reasons: tuple[str, ...]
    evidence: CutEvidence


def _evaluate_evidence(order: CutOrder, events: tuple[ClampEvent, ...], actual: ClampEvent | None) -> CutEvidence:
    if actual is None:
        return CutEvidence(None, None, None, None, '尚未实剪')
    marks = {order.mark_one, order.mark_two}
    if order.policy == PRE_CUT:
        # 口径一：凭实剪夹次、剪前在实剪格读到的笔号认出剪下片。
        witnesses = [
            event for event in events
            if event.kind == 'read' and event.clamp == actual.clamp
            and event.seq < actual.seq and event.slot == actual.slot
        ]
        if not witnesses:
            return CutEvidence(None, None, actual.clamp, None,
                               '实剪夹次缺少剪取格的剪前读数')
        read_marks = {event.mark for event in witnesses}
        if read_marks - marks:
            return CutEvidence(None, None, actual.clamp, None,
                               '剪前读数认出的笔号不属于本单待辨原笔')
        if len(read_marks) != 1:
            return CutEvidence(None, None, actual.clamp, None,
                               '剪前读数不能唯一认出剪下片原笔')
        witness = witnesses[-1]
        cut_mark = next(iter(read_marks))
        return CutEvidence(cut_mark, None, actual.clamp, witness, None)

    # 口径二：先剪，再凭同次留夹格读数；剪后读数才是现场依据。
    witnesses = [
        event for event in events
        if event.kind == 'read' and event.clamp == actual.clamp
        and event.seq > actual.seq and event.slot == order.kept_slot
    ]
    if not witnesses:
        return CutEvidence(None, None, actual.clamp, None,
                           '缺少同次留夹格的剪后读数')
    read_marks = {event.mark for event in witnesses}
    if read_marks - marks:
        return CutEvidence(None, None, actual.clamp, None,
                           '留夹格读数认出的笔号不属于本单待辨原笔')
    if len(read_marks) != 1:
        return CutEvidence(None, None, actual.clamp, None,
                           '留夹格读数不能唯一认出留夹原笔')
    kept_mark = next(iter(read_marks))
    remaining = marks - {kept_mark}
    if len(remaining) != 1:
        return CutEvidence(None, kept_mark, actual.clamp, None,
                           '留夹原笔与待辨原笔对不上')
    cut_mark = next(iter(remaining))
    return CutEvidence(cut_mark, kept_mark, actual.clamp, witnesses[-1], None)


def build_status(
    db, order: CutOrder, events: tuple[ClampEvent, ...], signed: bool = False
) -> CutStatus:
    mounts = [event for event in events if event.kind == 'mount']
    current_clamp = max((event.clamp for event in mounts), default=None)
    actual = next((event for event in events if event.kind == 'cut'), None)
    cut_correct = actual is not None and actual.slot == order.selected_slot
    evidence = _evaluate_evidence(order, events, actual)
    reasons: list[str] = []

    if actual is None:
        if not mounts:
            reasons.append('夹台尚未装夹本张湿样')
        else:
            if order.policy == PRE_CUT:
                ready = [
                    event for event in events
                    if event.kind == 'read' and event.clamp == current_clamp
                    and event.slot == order.selected_slot
                ]
                if not ready:
                    reasons.append(f'当前夹次尚无剪取格 {order.selected_slot} 的剪前读数，暂不准剪')
            else:
                reasons.append('口径二可先实剪，剪后须补同次留夹格读数')
        can_cut = not reasons
    else:
        can_cut = False
        if not cut_correct:
            reasons.append(f'实际剪中 {actual.slot} 格，与选定剪取格 {order.selected_slot} 不符，按剪错格记已剪')
        if evidence.blocker is not None:
            reasons.append(evidence.blocker)

    can_sign = actual is not None and cut_correct and evidence.blocker is None and not signed
    if signed:
        reasons.append('专册已签发')
    elif not can_sign and actual is not None and cut_correct and evidence.blocker is not None:
        reasons.append('现场依据不足，暂不能签专册')

    return CutStatus(order, events, current_clamp, actual, cut_correct, can_cut, can_sign,
                     tuple(reasons), evidence)
