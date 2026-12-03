"""
Seeing the platform run, without owning the stack it is seen in.

Three pillars, and the first decision was which of them this platform already had and which it
was about to duplicate.

**It already has logs, and they are not these.** The audit trail is structured, append only and
hash chained, and it would be the obvious thing to point an observability stack at. That would be
a mistake, and an expensive one to undo: the trail is evidence, with a retention policy somebody
is held to and an integrity guarantee that is the whole point of it. Telemetry is operational,
lossy on purpose, and thrown away on a schedule chosen for cost. Point a collector at the trail
and the collector's retention starts governing the evidence. So these are separate streams that
describe the same events, deliberately, and the trail is never a telemetry source.

**Traces are the natural shape here.** What a Builder does is run one command, and that command
does several things in order: copy a template, check gates, pin an image, write a record. A trace
with a span per step is exactly that, and it answers the question a Builder actually asks, which
is not "is the platform up" but "where did my twenty seconds go".

**Metrics are derived from the spans rather than emitted beside them.** Emitting both is two
sources of the same truth, and they drift the first time somebody adds a span and forgets the
counter. Every number in `observability/slo.py` is computed from spans.

**Where it goes is deliberately not a vendor.** Spans are written in the OTLP shape, to stderr
when asked and to a file when `PLATFORM_TELEMETRY_FILE` names one, because the client's stack is
whatever the client already runs and every collector in use anywhere can read a file of JSON
lines. The platform emits the shape. The exporter is the client's. Same stance as the alerting,
for the same reason.

**A broken telemetry sink never breaks the thing it is watching.** Every write is guarded, and a
failure prints and carries on. Observability that can take down the platform it observes has
inverted its own purpose.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Iterator

TELEMETRY_FILE_ENV = "PLATFORM_TELEMETRY_FILE"
TELEMETRY_STDERR_ENV = "PLATFORM_TELEMETRY_STDERR"

#: What the spans say they came from. OTLP calls this the resource, and a client's stack uses it
#: to tell this platform's spans apart from everything else arriving at the same collector.
SERVICE = "pe-agentic-platform"

OK, ERROR = "OK", "ERROR"


@dataclass(frozen=True)
class Span:
    """One step, in the OTLP shape, so a client's collector needs no translation."""
    name: str
    trace_id: str
    span_id: str
    parent_span_id: str
    start_time_unix_nano: int
    end_time_unix_nano: int
    status_code: str
    status_message: str
    attributes: dict = field(default_factory=dict)

    @property
    def milliseconds(self) -> float:
        return (self.end_time_unix_nano - self.start_time_unix_nano) / 1_000_000

    def otlp(self) -> dict:
        return {"resource": {"service.name": SERVICE}} | asdict(self)


class Tracer:
    """Spans for one process. The clock and the id source are arguments so tests can pin them."""

    def __init__(self, sinks: tuple[Callable[[Span], None], ...] | None = None,
                 clock: Callable[[], int] = time.time_ns,
                 ids: Callable[[int], str] = secrets.token_hex) -> None:
        self.sinks = sinks if sinks is not None else (to_stderr, to_file)
        self.clock, self.ids = clock, ids
        self.trace_id = ids(16)
        self.emitted: list[Span] = []
        self._stack: list[str] = []

    @contextmanager
    def span(self, name: str, **attributes) -> Iterator[dict]:
        """One step. The yielded dict is the span's attributes, writable while it runs.

        The status is set from what happened rather than passed in: an exception is an ERROR, and
        a step that set `ok = False` on itself is an ERROR with its own reason. A refusal is not
        an error, which is the distinction the whole platform turns on, so a gate that correctly
        refuses leaves the span OK and says so in an attribute.
        """
        span_id = self.ids(8)
        parent = self._stack[-1] if self._stack else ""
        self._stack.append(span_id)
        started = self.clock()
        live = dict(attributes)
        try:
            yield live
        except BaseException as err:  # noqa: BLE001 - recorded, then re-raised untouched
            self._finish(name, span_id, parent, started, ERROR,
                         f"{type(err).__name__}: {err}", live)
            raise
        else:
            failed = live.pop("ok", True) is False
            self._finish(name, span_id, parent, started,
                         ERROR if failed else OK, str(live.pop("why", "")), live)
        finally:
            self._stack.pop()

    def _finish(self, name, span_id, parent, started, code, message, attributes) -> None:
        span = Span(name=name, trace_id=self.trace_id, span_id=span_id, parent_span_id=parent,
                    start_time_unix_nano=started, end_time_unix_nano=self.clock(),
                    status_code=code, status_message=message,
                    attributes={k: v for k, v in attributes.items() if v is not None})
        self.emitted.append(span)
        for sink in self.sinks:
            try:
                sink(span)
            except Exception as err:  # noqa: BLE001 - a sink must never break what it watches
                print(f"telemetry sink {getattr(sink, '__name__', sink)} failed: {err}",
                      file=sys.stderr)


# ----------------------------------------------------------------------------- the sinks

def to_stderr(span: Span) -> None:
    """Off unless asked for. A Builder running one command does not want a span dump."""
    if os.environ.get(TELEMETRY_STDERR_ENV):
        print(json.dumps(span.otlp()), file=sys.stderr)


def to_file(span: Path | Span) -> None:
    target = os.environ.get(TELEMETRY_FILE_ENV)
    if not target:
        return
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(span.otlp()) + "\n")


def read(path: Path) -> list[Span]:
    """Spans back off disk, for the SLI calculations. Unreadable lines are skipped, not raised.

    Telemetry is lossy by design and a half written line at the end of a file is the ordinary
    shape of that. Refusing to read the whole file because of one truncated record would make
    the observability stack the thing that fails.
    """
    if not Path(path).exists():
        return []
    spans = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            raw = json.loads(line)
            raw.pop("resource", None)
            spans.append(Span(**raw))
        except (json.JSONDecodeError, TypeError):
            continue
    return spans


#: The tracer the platform's own commands use. One per process, so every span a single command
#: emits shares a trace id and a Builder's run is one thing rather than a scatter of events.
_current: Tracer | None = None


def tracer() -> Tracer:
    global _current  # noqa: PLW0603 - one tracer per process is the point
    if _current is None:
        _current = Tracer()
    return _current


@contextmanager
def span(name: str, **attributes) -> Iterator[dict]:
    with tracer().span(name, **attributes) as live:
        yield live


def reset() -> None:
    """Start a new trace. Called by tests, and by nothing else."""
    global _current  # noqa: PLW0603
    _current = None
