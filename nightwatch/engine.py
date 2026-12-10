import asyncio
import heapq
import logging
from collections import Counter
from dataclasses import dataclass

from .features import History, facts_for
from .rules import CompilationError, Compiler, empty_ruleset
from .validation import IN, OUT, Invalid, validate

log = logging.getLogger(__name__)
ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


def error(code, status=400):
    return status, {"error": code}


class Bank:
    def __init__(self, config):
        self.balances = {account["account_id"]: account["balance"] for account in config["accounts"]}
        self.owners = {account["account_id"]: account["customer_id"] for account in config["accounts"]}
        self.ruleset = empty_ruleset(config["rules"])
        self.capacity = config["hold_capacity_per_hour"]
        self.hourly = Counter()
        self.frozen = set()
        self.fraud = set()
        self.holds = {}
        self.history = History()
        self.events = {}
        self.ended = False

    def validate_accounts(self, event):
        if event["type"] not in OUT + IN:
            return
        account = event["account_id"]
        recipient = self.recipient(event)
        if account not in self.balances or (recipient is not None and recipient not in self.balances):
            raise Invalid("UNKNOWN_ACCOUNT")
        if self.owners[account] != event["customer"]["id"] or recipient == account:
            raise Invalid("INVALID_FIELD")

    @staticmethod
    def recipient(event):
        if event["type"] == "TRANSFER" and event["rail"] == "INTERNAL":
            return event["counterparty"]["account_id"]
        return None

    def verdict(self, event):
        ref = event["ref_seq"]
        fraud = event["verdict"] == "FRAUD"
        original = self.events.get(ref)
        if fraud and original and original["type"] == "TRANSFER":
            self.fraud.add(original["counterparty"]["account_id"])
        hold = self.holds.pop(ref, None)
        if hold:
            source, amount, recipient = hold
            if fraud:
                self.balances[source] += amount
            elif recipient is not None:
                self.balances[recipient] += amount

    def money(self, event):
        account, amount = event["account_id"], event["amount"]
        available = self.balances[account]
        facts = None
        actions = []
        matched = []
        if event["type"] in IN:
            decision, reasons = "APPROVE", ["NONE"]
            self.balances[account] += amount
        elif account in self.frozen:
            decision, reasons = "DECLINE", ["ACCOUNT_FROZEN"]
        elif available < amount:
            decision, reasons = "DECLINE", ["INSUFFICIENT_FUNDS"]
        else:
            facts = facts_for(self.ruleset.names, event, available, self.fraud, self.history)
            decision, reasons, matched, freeze = self.ruleset.evaluate(event, facts)
            hour = (event["time"].date(), event["time"].hour)
            if decision == "HOLD" and self.hourly[hour] >= self.capacity:
                decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            if decision == "DECLINE" and freeze:
                self.frozen.add(account)
                actions.append({"type": "FREEZE", "account_id": account})
            if decision != "DECLINE":
                recipient = self.recipient(event)
                self.balances[account] -= amount
                if decision == "HOLD":
                    self.hourly[hour] += 1
                    self.holds[event["seq"]] = (account, amount, recipient)
                elif recipient is not None:
                    self.balances[recipient] += amount
        explanation = f"{decision} ({', '.join(reasons)})"
        if matched:
            explanation += f". Matched rules: {', '.join(matched)}"
        elif facts is not None and reasons != ["HOLD_CAPACITY_EXCEEDED"]:
            explanation += ". Applied the ruleset default"
        elif event["type"] in IN:
            explanation += ". Incoming credit"
        result = {
            "decision": decision, "reason_codes": reasons, "matched_rules": matched,
            "actions": actions, "balance_after": self.balances[account], "explanation": explanation,
        }
        if facts is not None:
            result["facts"] = facts
        return result

    async def process(self, event, compiler, deadline):
        kind = event["type"]
        response = (200, ACK)
        if kind in OUT + IN:
            response = (200, self.money(event))
        elif kind == "ANALYST_VERDICT":
            self.verdict(event)
        elif kind == "SESSION_END":
            self.ended = True
        elif kind in ("SESSION_START", "RULES_UPDATE"):
            raw = event["config"]["rules"] if kind == "SESSION_START" else event["rules"]
            try:
                self.ruleset = await compiler.compile(raw, deadline)
            except CompilationError:
                response = error("COMPILATION_FAILED", 422)
        self.events[event["seq"]] = event
        self.history.add(event)
        return response


@dataclass
class Delivery:
    event: dict
    canonical: str
    future: asyncio.Future
    accepted: float


class Session:
    def __init__(self, config, compiler):
        self.bank = Bank(config)
        self.compiler = compiler
        self.gap = config["gap_timeout_ms"] / 1000
        self.expected = 1
        self.pending = {}
        self.sequences = []
        self.completed = {}
        self.changed = asyncio.Event()
        self.worker = None
        self.last_time = None

    async def submit(self, raw, canonical):
        seq = raw["seq"]
        if seq in self.completed:
            original, response = self.completed[seq]
            return response if original == canonical else error("PAYLOAD_MISMATCH", 409)
        if seq in self.pending:
            delivery = self.pending[seq]
            if delivery.canonical != canonical:
                return error("PAYLOAD_MISMATCH", 409)
            return await asyncio.shield(delivery.future)
        if seq < self.expected or self.bank.ended:
            return error("STALE_SEQ", 409)
        event = validate(raw)
        self.bank.validate_accounts(event)
        if self.last_time is not None and event["time"] <= self.last_time:
            raise Invalid("INVALID_FIELD")
        loop = asyncio.get_running_loop()
        delivery = Delivery(event, canonical, loop.create_future(), loop.time())
        self.pending[seq] = delivery
        heapq.heappush(self.sequences, seq)
        self.changed.set()
        if self.worker is None:
            self.worker = asyncio.create_task(self.drain())
        return await asyncio.shield(delivery.future)

    async def drain(self):
        loop = asyncio.get_running_loop()
        gap_started = None
        try:
            while self.sequences:
                seq = self.sequences[0]
                delivery = self.pending[seq]
                if seq != self.expected and not self.bank.ended:
                    if gap_started is None:
                        gap_started = loop.time()
                    remaining = min(gap_started + self.gap, delivery.accepted + 7.5) - loop.time()
                    if remaining > 0:
                        self.changed.clear()
                        try:
                            await asyncio.wait_for(self.changed.wait(), remaining)
                        except TimeoutError:
                            pass
                        continue
                    self.expected = seq
                heapq.heappop(self.sequences)
                event = delivery.event
                if self.bank.ended:
                    response = error("STALE_SEQ", 409)
                elif self.last_time is not None and event["time"] <= self.last_time:
                    response = error("INVALID_FIELD")
                else:
                    deadline = min(loop.time() + 4.5, delivery.accepted + 7.5)
                    response = await self.bank.process(event, self.compiler, deadline)
                    self.last_time = event["time"]
                    self.expected = seq + 1
                    self.completed[seq] = (delivery.canonical, response)
                    gap_started = None
                del self.pending[seq]
                delivery.future.set_result(response)
        except Exception as exc:
            log.exception("Unexpected session processing failure")
            for delivery in self.pending.values():
                delivery.future.set_exception(exc)
            self.pending.clear()
            self.sequences.clear()
        finally:
            self.worker = None


class SessionManager:
    def __init__(self):
        self.compiler = Compiler()
        self.sessions = {}

    async def dispatch(self, raw, canonical):
        # This section contains no await, so a single ASGI event loop can create
        # at most one session for a given identifier.
        session_id = raw.get("session_id")
        seq = raw.get("seq")
        if type(session_id) is not str or type(seq) is not int or seq < 1:
            validate(raw)
        session = self.sessions.get(session_id)
        if session is None:
            event = validate(raw)
            if event["type"] != "SESSION_START":
                return error("UNKNOWN_SESSION")
            session = self.sessions[session_id] = Session(event["config"], self.compiler)
        return await session.submit(raw, canonical)


manager = SessionManager()
