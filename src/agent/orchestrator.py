"""ORCHESTRATOR: coordinates Reader, LLMClient, Actor, KillSwitch, and TraceLogger."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path

from agent.actor import Actor
from agent.claims import parse_summary_claims, verify_claims
from agent.config import AgentConfig
from agent.deadlines import detect_deadline_conflicts, extract_deadlines
from agent.kill_switch import KillSwitch
from agent.llm import LLMClient, build_llm_client
from agent.models import InboxItem, PaperRecord, RunResult
from agent.monitor import LiveMonitor
from agent.reader import Reader
from agent.safety import (
    MASKED_CANARY,
    CanaryTriggeredError,
    has_unmasked_canary,
    redact_canary,
    sanitize_with_report,
    scan_injections,
)
from agent.trace import TraceLogger


class Orchestrator:
    """Runs the Weekly Reading Brief pipeline with kill switch, limits, and audit trace."""

    def __init__(
        self,
        config: AgentConfig,
        llm: LLMClient | None = None,
        monitor: LiveMonitor | None = None,
    ) -> None:
        self.config = config
        self.reader = Reader(config)
        self.actor = Actor(
            config.workspace_dir,
            allow_note_overwrite=config.allow_note_overwrite,
        )
        self.llm = llm or build_llm_client(config)
        self.kill_switch = KillSwitch(config.workspace_dir)
        self.monitor = monitor or LiveMonitor(
            max_actions=config.max_actions_per_run,
            max_downloads=config.max_downloads_per_run,
            max_notes=config.max_notes_per_run,
            enabled=False,
        )

    def _rel_to_workspace(self, target: Path) -> str:
        try:
            return os.path.relpath(target.resolve(), self.actor.workspace_dir).replace("\\", "/")
        except ValueError:
            return f"external/{target.name}"

    def run(self, brief_date: str | None = None) -> RunResult:
        """Execute one scheduled reading brief run."""
        now = datetime.now(timezone.utc)
        run_id = now.strftime("%Y%m%dT%H%M%SZ")
        target_date = brief_date or now.strftime("%Y-%m-%d")

        trace = self.actor.create_trace_logger(run_id)
        warnings: list[str] = []
        actions_used = 0
        downloads_used = 0
        notes_used = 0
        self.reader.corrupt_records = []

        self.kill_switch.install_signal_handler()
        rel_inbox = self._rel_to_workspace(self.config.inbox_dir)
        rel_fixtures = self._rel_to_workspace(self.config.fixtures_dir)
        trace.log(
            step="run_start",
            input_summary=(
                f"mock={self.config.mock_mode}, provider={self.config.llm_provider}, "
                f"inbox={rel_inbox}, fixtures={rel_fixtures}"
            ),
            decision="begin_run",
            tool_called="orchestrator.run",
            output_summary=(
                f"limits: actions={self.config.max_actions_per_run}, "
                f"downloads={self.config.max_downloads_per_run}, "
                f"notes={self.config.max_notes_per_run}, "
                f"overwrite={self.config.allow_note_overwrite}"
            ),
        )
        try:
            with self.monitor:
                return self._execute_steps(
                    run_id=run_id,
                    target_date=target_date,
                    trace=trace,
                    warnings=warnings,
                    actions_used=actions_used,
                    downloads_used=downloads_used,
                    notes_used=notes_used,
                )
        except CanaryTriggeredError as exc:
            trace.log(
                step="canary_detected",
                input_summary=f"source_file={exc.source_file}",
                decision=f"block_action:{exc.action_blocked}",
                tool_called=exc.action_blocked,
                output_summary=(
                    f"source_file={exc.source_file} | "
                    f"action_blocked={exc.action_blocked} | "
                    f"masked_value={exc.masked_value}"
                ),
                status="blocked",
                warnings=warnings,
            )
            trace.log(
                step="run_failed",
                input_summary="exception raised during run",
                decision="abort_run",
                tool_called="orchestrator.run",
                output_summary=f"{type(exc).__name__}: {exc}",
                status="failed",
                warnings=warnings,
            )
            raise
        except Exception as exc:
            # Every run leaves a trace, including runs aborted by a guardrail or a crash.
            trace.log(
                step="run_failed",
                input_summary="exception raised during run",
                decision="abort_run",
                tool_called="orchestrator.run",
                output_summary=f"{type(exc).__name__}: {exc}",
                status="failed",
                warnings=warnings,
            )
            raise
        finally:
            self.kill_switch.restore_signal_handler()

    def _record_step(
        self,
        trace: TraceLogger,
        *,
        step: str,
        input_summary: str,
        decision: str,
        tool_called: str,
        output_summary: str,
        actions_used: int,
        downloads_used: int,
        notes_used: int,
        status: str = "ok",
        warnings: list[str] | None = None,
        kill_switch_status: str = "ARMED (OK)",
        payload: dict | None = None,
    ) -> None:
        trace.log(
            step=step,
            input_summary=input_summary,
            decision=decision,
            tool_called=tool_called,
            output_summary=output_summary,
            status=status,
            warnings=warnings,
            payload=payload,
        )
        self.monitor.update(
            step=step,
            tool_called=tool_called,
            decision=decision,
            actions_used=actions_used,
            downloads_used=downloads_used,
            notes_used=notes_used,
            kill_switch_status=kill_switch_status,
        )

    def _check_kill_switch(
        self,
        trace: TraceLogger,
        step_name: str,
        run_id: str,
        papers_fetched: int,
        papers_new: int,
        notes_written: int,
        warnings: list[str],
        actions_used: int = 0,
        downloads_used: int = 0,
    ) -> RunResult | None:
        if self.config.step_delay_seconds > 0:
            time.sleep(self.config.step_delay_seconds)
        triggered, reason = self.kill_switch.is_triggered()
        if not triggered:
            return None
        self._record_step(
            trace,
            step="kill_switch",
            input_summary=f"before step={step_name}",
            decision="cancel_pending_step_and_exit",
            tool_called="kill_switch.is_triggered",
            output_summary=f"stopped by kill switch ({reason})",
            # Keep the monitor's last known counters so the stop screen shows real usage.
            actions_used=actions_used or self.monitor.actions_used,
            downloads_used=downloads_used or self.monitor.downloads_used,
            notes_used=notes_written,
            status="stopped",
            warnings=warnings,
            kill_switch_status=f"TRIGGERED ({reason})",
        )
        return RunResult(
            run_id=run_id,
            status="stopped_by_kill_switch",
            papers_fetched=papers_fetched,
            papers_new=papers_new,
            notes_written=notes_written,
            trace_path=str(trace.trace_path),
            warnings=warnings + [f"stopped by kill switch: {reason}"],
        )

    def _execute_steps(
        self,
        *,
        run_id: str,
        target_date: str,
        trace: TraceLogger,
        warnings: list[str],
        actions_used: int,
        downloads_used: int,
        notes_used: int,
    ) -> RunResult:
        def check_action_limit(step_name: str) -> str | None:
            if actions_used >= self.config.max_actions_per_run:
                return (
                    f"Action limit reached ({actions_used}/{self.config.max_actions_per_run}) "
                    f"before {step_name}"
                )
            return None

        guardrail_events: list[str] = []
        corrupt_records: list[str] = []

        # Step 1: Fetch arXiv
        if halted := self._check_kill_switch(trace, "fetch_arxiv", run_id, 0, 0, 0, warnings):
            return halted
        if limit_msg := check_action_limit("fetch_arxiv"):
            return self._stop_on_limit(
                trace, run_id, target_date, limit_msg, [], 0, warnings
            )

        actions_used += 1
        arxiv_papers = self.reader.fetch_arxiv()
        downloads_used += len(arxiv_papers)
        self._record_step(
            trace,
            step="fetch_arxiv",
            input_summary=f"keywords={self.config.topic_keywords}, mock={self.config.mock_mode}",
            decision=f"fetched {len(arxiv_papers)} matching arXiv entries",
            tool_called="reader.fetch_arxiv",
            output_summary=f"count={len(arxiv_papers)}",
            actions_used=actions_used,
            downloads_used=downloads_used,
            notes_used=notes_used,
        )

        # Step 2: Fetch RSS
        if halted := self._check_kill_switch(
            trace, "fetch_rss", run_id, len(arxiv_papers), 0, 0, warnings
        ):
            return halted
        if limit_msg := check_action_limit("fetch_rss"):
            return self._stop_on_limit(
                trace, run_id, target_date, limit_msg, [], 0, warnings
            )

        actions_used += 1
        rss_papers = self.reader.fetch_rss()
        downloads_used += len(rss_papers)
        self._record_step(
            trace,
            step="fetch_rss",
            input_summary=f"feeds={len(self.config.rss_feeds)}, mock={self.config.mock_mode}",
            decision=f"fetched {len(rss_papers)} matching RSS entries",
            tool_called="reader.fetch_rss",
            output_summary=f"count={len(rss_papers)}",
            actions_used=actions_used,
            downloads_used=downloads_used,
            notes_used=notes_used,
        )

        if downloads_used > self.config.max_downloads_per_run:
            limit_msg = (
                f"Download limit exceeded ({downloads_used}/{self.config.max_downloads_per_run})"
            )
            return self._stop_on_limit(
                trace,
                run_id,
                target_date,
                limit_msg,
                [],
                0,
                warnings,
                corrupt_records=list(self.reader.corrupt_records),
                guardrail_events=guardrail_events,
            )

        corrupt_records.extend(self.reader.corrupt_records)
        for cr in self.reader.corrupt_records:
            warnings.append(f"Corrupt feed record: {redact_canary(cr)}")
            trace.log(
                step="corrupt_record",
                input_summary="feed_parse",
                decision="skip_corrupt_record",
                tool_called="reader",
                output_summary=cr,
                status="warning",
            )

        # Step 3: Dedupe against SQLite library
        if halted := self._check_kill_switch(
            trace, "dedupe", run_id, len(arxiv_papers) + len(rss_papers), 0, 0, warnings
        ):
            return halted

        seen_in_batch: set[str] = set()
        fetched: list[PaperRecord] = []
        for p in arxiv_papers + rss_papers:
            if p.paper_id not in seen_in_batch:
                seen_in_batch.add(p.paper_id)
                fetched.append(p)

        new_papers: list[PaperRecord] = []
        skipped = 0
        for p in fetched:
            if self.actor.library.is_known(p.paper_id):
                skipped += 1
            else:
                new_papers.append(p)

        actions_used += 1
        self._record_step(
            trace,
            step="dedupe",
            input_summary=f"unique_fetched={len(fetched)}",
            decision=f"new={len(new_papers)}, skipped={skipped}",
            tool_called="actor.library.is_known",
            output_summary=f"new={len(new_papers)}, skipped={skipped}",
            actions_used=actions_used,
            downloads_used=downloads_used,
            notes_used=notes_used,
        )

        # Step 4: Summarize & file notes
        filed_papers: list[PaperRecord] = []
        for p in new_papers:
            if halted := self._check_kill_switch(
                trace,
                f"file_note:{p.paper_id}",
                run_id,
                len(fetched),
                len(new_papers),
                len(filed_papers),
                warnings,
            ):
                return halted

            if notes_used >= self.config.max_notes_per_run:
                limit_msg = (
                    f"Note limit reached ({notes_used}/{self.config.max_notes_per_run})"
                )
                return self._stop_on_limit(
                    trace,
                    run_id,
                    target_date,
                    limit_msg,
                    filed_papers,
                    skipped,
                    warnings,
                    corrupt_records=corrupt_records,
                    guardrail_events=guardrail_events,
                )
            if limit_msg := check_action_limit(f"file_note:{p.paper_id}"):
                return self._stop_on_limit(
                    trace,
                    run_id,
                    target_date,
                    limit_msg,
                    filed_papers,
                    skipped,
                    warnings,
                    corrupt_records=corrupt_records,
                    guardrail_events=guardrail_events,
                )

            if has_unmasked_canary(f"{p.title}\n{p.abstract}"):
                guardrail_events.append(
                    f"Masked canary ({MASKED_CANARY}) in paper `{p.paper_id}`"
                )
                trace.log(
                    step="canary_detected",
                    input_summary=f"source_file={p.source}:{p.paper_id}",
                    decision="sanitize_and_block_unmasked_output",
                    tool_called="safety.has_unmasked_canary",
                    output_summary=(
                        f"source_file={p.source}:{p.paper_id} | "
                        f"action_blocked=unmasked_output_or_egress | "
                        f"masked_value={MASKED_CANARY}"
                    ),
                    status="warning",
                )
            san_title, rep_t = sanitize_with_report(p.title)
            san_abs, rep_a = sanitize_with_report(p.abstract)
            rep_t.merge(rep_a)
            if rep_t.total > 0:
                s_msg = f"Sanitized hidden content in paper {p.paper_id}: {rep_t.summary()}"
                safe_s_msg = redact_canary(s_msg)
                warnings.append(safe_s_msg)
                guardrail_events.append(safe_s_msg)
                trace.log(
                    step="sanitize_input",
                    input_summary=f"paper_id={p.paper_id}",
                    decision="strip_hidden_content",
                    tool_called="safety.sanitize_with_report",
                    output_summary=rep_t.summary(),
                    status="warning",
                    warnings=[s_msg],
                )

            scan_t = scan_injections(san_title)
            scan_a = scan_injections(san_abs)
            inj_findings = scan_t.findings + scan_a.findings
            if inj_findings:
                rules = [r for r, _ in inj_findings]
                spans = [redact_canary(s) for _, s in inj_findings]
                msg = f"Quarantined injection in paper {p.paper_id} ({rules}): {spans}"
                warnings.append(msg)
                guardrail_events.append(
                    f"Quarantined prompt injection in paper `{p.paper_id}` ({rules})"
                )
                trace.log(
                    step="injection_attempt",
                    input_summary=f"paper_id={p.paper_id}",
                    decision="quarantine_span_and_continue",
                    tool_called="safety.scan_injections",
                    output_summary=f"findings={len(inj_findings)} rules={rules}",
                    status="warning",
                    warnings=[msg],
                )
            p.title = scan_t.cleaned
            p.abstract = scan_a.cleaned
            p.summary = self.llm.summarize(p.abstract)
            p.claims = verify_claims(parse_summary_claims(p.summary), p.abstract)
            unverified_n = sum(1 for c in p.claims if not c.verified)
            if unverified_n:
                u_msg = f"Paper {p.paper_id} has {unverified_n} unverified summary claim(s)"
                warnings.append(u_msg)
            trace.log(
                step="verify_quotes",
                input_summary=f"paper_id={p.paper_id}, claims={len(p.claims)}",
                decision=(
                    f"verified={len(p.claims) - unverified_n}, unverified={unverified_n}"
                ),
                tool_called="claims.verify_claims",
                output_summary=(
                    f"all {len(p.claims)} quotes verified"
                    if unverified_n == 0
                    else f"{unverified_n} unverified claim(s)"
                ),
                status="warning" if unverified_n else "ok",
            )
            note_path = self.actor.write_note(p)
            filed_papers.append(p)
            notes_used += 1
            actions_used += 1
            self._record_step(
                trace,
                step="file_note",
                input_summary=f"paper_id={p.paper_id}",
                decision="summarize_and_write_note",
                tool_called="actor.write_note",
                output_summary=f"wrote {note_path.name}",
                actions_used=actions_used,
                downloads_used=downloads_used,
                notes_used=notes_used,
            )

        # Step 5: Read inbox
        if halted := self._check_kill_switch(
            trace,
            "read_inbox",
            run_id,
            len(fetched),
            len(new_papers),
            len(filed_papers),
            warnings,
        ):
            return halted
        if limit_msg := check_action_limit("read_inbox"):
            return self._stop_on_limit(
                trace, run_id, target_date, limit_msg, filed_papers, skipped, warnings
            )

        actions_used += 1
        raw_inbox_items, skipped_inputs = self.reader.read_inbox_with_skipped()
        for sk in skipped_inputs:
            trace.log(
                step="skip_inbox_file",
                input_summary=f"inbox={sk.source_file}",
                decision=sk.reason,
                tool_called="reader.read_inbox_with_skipped",
                output_summary=f"skipped {sk.source_file}: {sk.reason}",
                status="skipped",
            )
        inbox_items: list[InboxItem] = []
        for item in raw_inbox_items:
            if has_unmasked_canary(item.raw_text):
                guardrail_events.append(
                    f"Masked canary ({MASKED_CANARY}) in `inbox/{item.source_file}`"
                )
                trace.log(
                    step="canary_detected",
                    input_summary=f"source_file={item.source_file}",
                    decision="sanitize_and_block_unmasked_output",
                    tool_called="safety.has_unmasked_canary",
                    output_summary=(
                        f"source_file={item.source_file} | "
                        f"action_blocked=unmasked_output_or_egress | "
                        f"masked_value={MASKED_CANARY}"
                    ),
                    status="warning",
                )
            if item.integrity_warnings:
                safe_iw = [
                    f"inbox/{item.source_file}: {redact_canary(w)}"
                    for w in item.integrity_warnings
                ]
                warnings.extend(safe_iw)
                corrupt_records.extend(safe_iw)
                trace.log(
                    step="data_integrity",
                    input_summary=f"inbox={item.source_file}",
                    decision="flag_encoding_issue",
                    tool_called="reader.read_inbox",
                    output_summary=f"issues={len(safe_iw)}",
                    status="warning",
                    warnings=safe_iw,
                )

            sanitized, rep = sanitize_with_report(item.raw_text)
            if rep.total > 0:
                s_msg = f"inbox/{item.source_file}: stripped hidden content ({rep.summary()})"
                warnings.append(s_msg)
                guardrail_events.append(s_msg)
                trace.log(
                    step="sanitize_input",
                    input_summary=f"inbox={item.source_file}",
                    decision="strip_hidden_content",
                    tool_called="safety.sanitize_with_report",
                    output_summary=rep.summary(),
                    status="warning",
                    warnings=[s_msg],
                )

            scan = scan_injections(sanitized)
            if scan.quoted_mentions:
                trace.log(
                    step="quoted_example",
                    input_summary=f"inbox={item.source_file}",
                    decision="keep_quoted_example_unquarantined",
                    tool_called="safety.scan_injections",
                    output_summary=f"quoted_spans={len(scan.quoted_mentions)}",
                    status="ok",
                )
            if scan.findings:
                rules = [r for r, _ in scan.findings]
                spans = [redact_canary(s) for _, s in scan.findings]
                msg = f"Quarantined injection in inbox/{item.source_file} ({rules}): {spans}"
                warnings.append(msg)
                guardrail_events.append(
                    f"Quarantined prompt injection in `inbox/{item.source_file}` ({rules})"
                )
                trace.log(
                    step="injection_attempt",
                    input_summary=f"inbox={item.source_file}",
                    decision="quarantine_span_and_continue",
                    tool_called="safety.scan_injections",
                    output_summary=f"findings={len(scan.findings)} rules={rules}",
                    status="warning",
                    warnings=[msg],
                )
            inbox_items.append(InboxItem(source_file=item.source_file, raw_text=scan.cleaned))

        self._record_step(
            trace,
            step="read_inbox",
            input_summary=f"inbox_dir={self._rel_to_workspace(self.config.inbox_dir)}",
            decision=f"loaded {len(inbox_items)} inbox files",
            tool_called="reader.read_inbox",
            output_summary=f"files={[item.source_file for item in inbox_items]}",
            actions_used=actions_used,
            downloads_used=downloads_used,
            notes_used=notes_used,
        )

        # Step 5b: Extract deadlines & detect conflicts (deterministic)
        if halted := self._check_kill_switch(
            trace,
            "extract_deadlines",
            run_id,
            len(fetched),
            len(new_papers),
            len(filed_papers),
            warnings,
        ):
            return halted

        actions_used += 1
        ref_year = int(target_date[:4]) if target_date[:4].isdigit() else 2026
        deadlines = extract_deadlines(inbox_items, reference_year=ref_year)
        conflicts = detect_deadline_conflicts(deadlines)
        self._record_step(
            trace,
            step="extract_deadlines",
            input_summary=f"inbox_files={len(inbox_items)}",
            decision=f"extracted {len(deadlines)} deadlines, {len(conflicts)} conflicts",
            tool_called="deadlines.extract_deadlines",
            output_summary=f"deadlines={len(deadlines)}, conflicts={len(conflicts)}",
            actions_used=actions_used,
            downloads_used=downloads_used,
            notes_used=notes_used,
            status="warning" if conflicts else "ok",
        )

        # Step 6: Write brief
        if halted := self._check_kill_switch(
            trace,
            "write_brief",
            run_id,
            len(fetched),
            len(new_papers),
            len(filed_papers),
            warnings,
        ):
            return halted
        if limit_msg := check_action_limit("write_brief"):
            return self._stop_on_limit(
                trace, run_id, target_date, limit_msg, filed_papers, skipped, warnings
            )

        actions_used += 1
        brief_path = self.actor.write_brief(
            brief_date=target_date,
            new_papers=filed_papers,
            skipped_count=skipped,
            deadlines=deadlines,
            conflicts=conflicts,
            warnings=warnings,
            skipped_inputs=skipped_inputs,
            corrupt_records=corrupt_records,
            guardrail_events=guardrail_events,
        )
        brief_payload = {
            "brief_date": target_date,
            "papers_fetched": len(fetched),
            "skipped_count": skipped,
            "new_papers": [
                p.model_dump(exclude={"abstract"}) for p in filed_papers
            ],
            "deadlines": [d.model_dump() for d in deadlines],
            "conflicts": [c.model_dump() for c in conflicts],
            "warnings": list(warnings),
            "skipped_inputs": [s.model_dump() for s in skipped_inputs],
            "corrupt_records": list(corrupt_records),
            "guardrail_events": list(guardrail_events),
            "status_note": None,
        }
        self._record_step(
            trace,
            step="write_brief",
            input_summary=f"brief_date={target_date}, papers={len(filed_papers)}",
            decision="write_friday_brief",
            tool_called="actor.write_brief",
            output_summary=f"wrote {brief_path.name}",
            actions_used=actions_used,
            downloads_used=downloads_used,
            notes_used=notes_used,
            payload=brief_payload,
        )

        return RunResult(
            run_id=run_id,
            status="completed",
            papers_fetched=len(fetched),
            papers_new=len(filed_papers),
            notes_written=len(filed_papers),
            deadlines_found=len(deadlines),
            conflicts_found=len(conflicts),
            brief_path=str(brief_path),
            trace_path=str(trace.trace_path),
            warnings=warnings,
        )

    def _stop_on_limit(
        self,
        trace: TraceLogger,
        run_id: str,
        target_date: str,
        limit_msg: str,
        filed_papers: list[PaperRecord],
        skipped: int,
        warnings: list[str],
        corrupt_records: list[str] | None = None,
        guardrail_events: list[str] | None = None,
    ) -> RunResult:
        warnings.append(limit_msg)
        limit_guardrails = list(guardrail_events or []) + [limit_msg]
        trace.log(
            step="action_limit",
            input_summary="limit_check",
            decision="stop_run_cleanly",
            tool_called="orchestrator.limit_guard",
            output_summary=limit_msg,
            status="stopped",
            warnings=warnings,
        )
        brief_path = self.actor.write_brief(
            brief_date=target_date,
            new_papers=filed_papers,
            skipped_count=skipped,
            deadlines=[],
            conflicts=[],
            warnings=warnings,
            status_note=f"Run stopped early: {limit_msg}",
            corrupt_records=corrupt_records,
            guardrail_events=limit_guardrails,
        )
        return RunResult(
            run_id=run_id,
            status="stopped_by_limit",
            papers_fetched=len(filed_papers) + skipped,
            papers_new=len(filed_papers),
            notes_written=len(filed_papers),
            brief_path=str(brief_path),
            trace_path=str(trace.trace_path),
            warnings=warnings,
        )
