import argparse
import json


class ClampFixture:
    """A single simulated clamp with independently marked scraps."""

    def __init__(self, papers):
        self._papers = {receipt: dict(marks) for receipt, marks in papers.items()}
        self._receipt = None
        self._clamp = None
        self._sequence = 0

    def _event(self, kind, **facts):
        self._sequence += 1
        return dict(kind=kind, seq=self._sequence, receipt=self._receipt, clamp=self._clamp, **facts)

    def mount(self, receipt):
        if receipt not in self._papers:
            raise KeyError(receipt)
        self._receipt = receipt
        self._clamp = self._sequence + 1
        return self._event("mount")

    def _mounted_paper(self):
        if self._receipt is None:
            raise RuntimeError("夹台未装纸")
        return self._papers[self._receipt]

    def read(self, slot):
        return self._event("read", slot=slot, mark=self._mounted_paper()[slot])

    def cut(self, slot):
        del self._mounted_paper()[slot]
        return self._event("cut", slot=slot)


def exercise(first, second, actual_slot):
    if first == second or min(first, second) < 1:
        raise ValueError("需要两个不同的正整数收件号")
    bench = ClampFixture({first: {"A": "X", "B": "Y", "C": "Z"}, second: {"A": "Y", "B": "X"}})
    other_slot = "B" if actual_slot == "A" else "A"
    return [
        bench.mount(first),
        bench.read("A"),
        bench.mount(second),
        bench.read("B"),
        bench.mount(first),
        bench.read("A"),
        bench.read("B"),
        bench.cut(actual_slot),
        bench.read(other_slot),
    ]


def verify():
    events = exercise(11, 12, "A")
    mounts = [event for event in events if event["kind"] == "mount"]
    assert [event["receipt"] for event in mounts] == [11, 12, 11]
    assert len({event["clamp"] for event in mounts}) == 3
    assert [event["seq"] for event in events] == list(range(1, 10))
    assert events[3]["mark"] == "X" and events[3]["receipt"] == 12
    assert len({event["clamp"] for event in events[5:]}) == 1
    assert events[5]["slot"] == events[7]["slot"] == "A"
    assert [(event["slot"], event["mark"]) for event in (events[6], events[8])] == [("B", "Y")] * 2
    assert exercise(11, 12, "B")[7]["slot"] == "B"
    bench = ClampFixture({11: {"A": "X", "B": "Y"}})
    bench.mount(11)
    bench.cut("A")
    bench.mount(11)
    try:
        bench.read("A")
    except KeyError:
        pass
    else:
        raise AssertionError("已剪去的 A 仍可读")
    assert bench.read("B")["mark"] == "Y"
    print("夹台样例核对通过：换夹号独立，实剪格离台，留夹格仍可读。")


def main():
    parser = argparse.ArgumentParser(description="生成湿样夹台的独立现场事件")
    parser.add_argument("--first", type=int, default=1, help="第一张湿样的实际收件号")
    parser.add_argument("--second", type=int, default=2, help="第二张湿样的实际收件号")
    parser.add_argument("--cut-at", choices=("A", "B"), default="A", help="夹台实际剪取格")
    parser.add_argument("--verify", action="store_true", help="核对样例台的实物读数")
    args = parser.parse_args()
    if args.verify:
        verify()
        return
    try:
        events = exercise(args.first, args.second, args.cut_at)
    except ValueError as error:
        parser.error(str(error))
    for event in events:
        print(json.dumps(event, ensure_ascii=False))


if __name__ == "__main__":
    main()
