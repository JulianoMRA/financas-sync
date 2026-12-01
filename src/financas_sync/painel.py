import calendar
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from financas_sync.bills import (
    CardStatus,
    anticipated_installments,
    card_status,
    due_date_for,
    is_card_payment,
    is_installment,
)
from financas_sync.categorize import Categorization, Categorizer, Review, direction_of, spend_amount
from financas_sync.confirmations import Confirmation, state_of
from financas_sync.domain import Account, Bill, Transaction, month_label
from financas_sync.planning import INCOME, OUTFLOW, Planned, Planning, Recurring

ZERO = Decimal("0.00")
REALIZED_LOOKBACK = timedelta(days=7)
OVERDUE_GRACE = timedelta(days=10)


@dataclass(frozen=True)
class Cycle:
    start: date
    end: date
    label: str

    def days_left(self, today: date) -> int:
        return max((self.end - today).days + 1, 1)


PLANNED_KIND = "planejado"


@dataclass(frozen=True)
class MonthFlow:
    label: str
    incomes: Decimal
    outflows: Decimal
    planned: Decimal
    bills: Decimal
    reserve: Decimal
    budget: Decimal

    @property
    def free(self) -> Decimal:
        return self.incomes - self.outflows - self.planned - self.bills - self.reserve

    @property
    def slack(self) -> Decimal:
        return self.free - self.budget


@dataclass(frozen=True)
class AgendaItem:
    on: date
    name: str
    amount: Decimal
    kind: str
    late: bool = False
    card: str | None = None


@dataclass(frozen=True)
class LimitUsage:
    name: str
    limit: Decimal
    spent: Decimal

    @property
    def remaining(self) -> Decimal:
        return self.limit - self.spent


@dataclass(frozen=True)
class ReviewItem:
    key: str
    on: date
    account: str
    description: str
    amount: Decimal
    direction: str = OUTFLOW


@dataclass(frozen=True)
class NextCycle:
    label: str
    start: date
    end: date
    starting_free: Decimal
    budget: Decimal = ZERO


@dataclass(frozen=True)
class Painel:
    today: date
    cycle: Cycle
    balance: Decimal
    pending_income: Decimal
    pending_outflows: Decimal
    card_debt: Decimal
    pending_reserve: Decimal
    cash_free: Decimal
    limits_free: Decimal | None
    next_cycle: NextCycle
    can_spend: Decimal
    per_day: Decimal
    agenda: tuple[AgendaItem, ...] = field(default_factory=tuple)
    limits: tuple[LimitUsage, ...] = field(default_factory=tuple)
    spending: tuple[tuple[str, Decimal], ...] = field(default_factory=tuple)
    reviews: tuple[ReviewItem, ...] = field(default_factory=tuple)
    cards: tuple[CardStatus, ...] = field(default_factory=tuple)
    orphan_reviews: tuple[Review, ...] = field(default_factory=tuple)


def clamped_date(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def month_cycle(day: date) -> Cycle:
    start = day.replace(day=1)
    end = clamped_date(day.year, day.month, 31)
    return Cycle(start, end, start.strftime("%Y-%m"))


def next_month_cycle(cycle: Cycle) -> Cycle:
    return month_cycle(cycle.end + timedelta(days=1))


def cycles_until(today: date, until: date) -> list[Cycle]:
    cycles: list[Cycle] = []
    cycle = month_cycle(today)
    while cycle.start <= until:
        cycles.append(cycle)
        cycle = next_month_cycle(cycle)
    return cycles


def occurrences(item: Recurring, cycle: Cycle) -> list[date]:
    if item.day is None:
        return [cycle.start] if item.active_in(cycle.label) else []
    dates: list[date] = []
    year, month = cycle.start.year, cycle.start.month
    while (year, month) <= (cycle.end.year, cycle.end.month):
        on = clamped_date(year, month, item.day)
        if cycle.start <= on <= cycle.end and item.active_in(f"{year:04d}-{month:02d}"):
            dates.append(on)
        year, month = add_months(year, month, 1)
    return dates


def close_to(value: Decimal, target: Decimal, tolerance: Decimal) -> bool:
    return abs(value - target) <= target * tolerance


def matches_pattern(item: Recurring, transaction: Transaction, is_card: bool, target: Decimal | None = None) -> bool:
    if not item.pattern or re.search(item.pattern, transaction.searchable_text, re.IGNORECASE) is None:
        return False
    if direction_of(transaction, is_card) != item.direction:
        return False
    return close_to(abs(transaction.amount), target if target is not None else item.amount, item.tolerance)


def latest_settlement(on: date, cycle: Cycle) -> date:
    # A charge may post a few days into the next month; past the grace period it would be next month's item.
    return max(cycle.end, on + OVERDUE_GRACE)


def in_window(item: Recurring, on: date, transaction: Transaction, cycle: Cycle) -> bool:
    if item.day is None:
        return cycle.start <= transaction.date <= cycle.end
    return on - REALIZED_LOOKBACK <= transaction.date <= latest_settlement(on, cycle)


def closest(transactions: list[Transaction], on: date) -> Transaction | None:
    return min(transactions, key=lambda transaction: (abs((transaction.date - on).days), transaction.id), default=None)


@dataclass(frozen=True)
class PlanMatches:
    """Plan items settled by a bank transaction, and the transaction that settled each."""

    settled: frozenset[tuple[str, date]] = frozenset()
    by_transaction: dict[str, str] = field(default_factory=dict)


def is_overdue(item: Recurring, on: date, today: date) -> bool:
    # Missing past the grace period is shown as "not identified" and never assumed paid; items without a day cannot be late.
    return item.pattern is not None and item.day is not None and on < today - OVERDUE_GRACE


def is_planned_overdue(planned: Planned, today: date) -> bool:
    return planned.on < (today - OVERDUE_GRACE if planned.pattern else today)


def signed(item: Recurring) -> Decimal:
    return item.amount if item.direction == INCOME else -item.amount


class PainelBuilder:
    def __init__(
        self,
        accounts: list[Account],
        transactions: list[Transaction],
        bills: list[Bill],
        planning: Planning,
        categorizer: Categorizer,
        today: date,
        confirmations: Iterable[Confirmation] = (),
    ) -> None:
        self._accounts = {account.id: account for account in accounts}
        self._transactions = transactions
        self._bills = bills
        self._planning = planning
        self._categorizer = categorizer
        self._today = today
        self._confirmations = list(confirmations)

    @property
    def today(self) -> date:
        return self._today

    @property
    def planning(self) -> Planning:
        return self._planning

    @property
    def accounts(self) -> dict[str, Account]:
        return dict(self._accounts)

    @property
    def transactions(self) -> list[Transaction]:
        return list(self._transactions)

    @property
    def bills(self) -> list[Bill]:
        return list(self._bills)

    def categorize(self, transaction: Transaction) -> Categorization:
        account = self._accounts[transaction.account_id]
        return self._categorizer.categorize(transaction, self.nickname(account), account.is_card)

    def cash_balance(self) -> Decimal:
        return sum((account.balance for account in self._accounts.values() if not account.is_card), ZERO)

    def is_confirmed(self, name: str, on: date) -> bool:
        return state_of(self._confirmations, name, on.strftime("%Y-%m")) is not None

    def nickname(self, account: Account) -> str:
        return self._planning.nickname(account.name, account.number)

    def is_legacy_card(self, account: Account) -> bool:
        card = self._planning.card(account.number)
        return bool(account.is_card and card and card.legacy)

    def is_legacy_installment(self, transaction: Transaction, account: Account) -> bool:
        # The projection counts a legacy card's installments in its bills, on top of the limits; purchases paid at once count like any card's.
        return self.is_legacy_card(account) and is_installment(transaction)

    def card_statuses(self) -> list[CardStatus]:
        statuses: list[CardStatus] = []
        for account in self._accounts.values():
            if not account.is_card:
                continue
            card = self._planning.card(account.number)
            if card is None and account.balance == ZERO:
                continue
            statuses.append(
                card_status(
                    account,
                    self.nickname(account),
                    card.due_day if card else 1,
                    card.closing_day if card else 1,
                    bool(card and card.legacy),
                    self._bills,
                    self._transactions,
                )
            )
        return statuses

    def recurring_items(self) -> list[Recurring]:
        # A subscription stays pending until it posts; once posted it is already inside the card bill.
        return [*self._planning.incomes, *self._planning.outflows, *self._planning.subscriptions]

    def candidates(self, cycle: Cycle) -> list[tuple[Transaction, bool]]:
        return [
            (transaction, self._accounts[transaction.account_id].is_card)
            for transaction in self._transactions
            if cycle.start - REALIZED_LOOKBACK <= transaction.date <= cycle.end + OVERDUE_GRACE
        ]

    def plan_matches(self, cycle: Cycle) -> PlanMatches:
        """Each transaction settles at most one item, or one same-day group paid with a single Pix (mesada + repasse)."""
        candidates = self.candidates(cycle)
        used: dict[str, str] = {}
        settled: set[tuple[str, date]] = set()

        def settle(items: list[Recurring], on: date, target: Decimal) -> None:
            first = items[0]
            options = [
                transaction
                for transaction, is_card in candidates
                if transaction.id not in used
                and in_window(first, on, transaction, cycle)
                and matches_pattern(first, transaction, is_card, target)
            ]
            chosen = closest(options, on)
            if chosen:
                used[chosen.id] = " + ".join(item.name for item in items)
                settled.update((item.name, on) for item in items)

        scheduled = sorted(
            ((item, on) for item in self.recurring_items() if item.pattern for on in occurrences(item, cycle)),
            key=lambda pair: (pair[1], pair[0].name),
        )
        groups: dict[tuple[str | None, str, date], list[Recurring]] = {}
        for item, on in scheduled:
            groups.setdefault((item.pattern, item.direction, on), []).append(item)
        for (_, _, on), items in groups.items():
            if len(items) > 1:
                settle(items, on, sum((item.amount for item in items), ZERO))
        for item, on in scheduled:
            if (item.name, on) not in settled:
                settle([item], on, item.amount)
        for planned in self._planning.planned:
            if not planned.pattern or not cycle.start <= planned.on <= cycle.end:
                continue
            options = [
                transaction
                for transaction, is_card in candidates
                if transaction.id not in used
                and transaction.date <= latest_settlement(planned.on, cycle)
                and direction_of(transaction, is_card) == OUTFLOW
                and re.search(planned.pattern, transaction.searchable_text, re.IGNORECASE)
            ]
            chosen = closest(options, planned.on)
            if chosen:
                used[chosen.id] = planned.name
                settled.add((planned.name, planned.on))
        return PlanMatches(frozenset(settled), used)

    def plan_transactions(self, cycle: Cycle) -> dict[str, str]:
        """Transactions that settle a plan item of this cycle, of the next one paid early or of the previous one paid late."""
        previous = month_cycle(cycle.start - timedelta(days=1))
        return {
            **self.plan_matches(previous).by_transaction,
            **self.plan_matches(next_month_cycle(cycle)).by_transaction,
            **self.plan_matches(cycle).by_transaction,
        }

    def pending_agenda(self, cycle: Cycle) -> list[AgendaItem]:
        settled = self.plan_matches(cycle).settled
        agenda: list[AgendaItem] = []
        for item in self.recurring_items():
            for on in occurrences(item, cycle):
                if self.is_confirmed(item.name, on):
                    continue
                paid = (item.name, on) in settled if item.pattern else on < self._today
                if not paid:
                    late = is_overdue(item, on, self._today)
                    agenda.append(AgendaItem(on, item.name, signed(item), item.direction, late, item.card))
        for planned in self._planning.planned:
            if not cycle.start <= planned.on <= cycle.end or self.is_confirmed(planned.name, planned.on):
                continue
            if (planned.name, planned.on) in settled:
                continue
            late = is_planned_overdue(planned, self._today)
            agenda.append(AgendaItem(planned.on, planned.name, -planned.amount, PLANNED_KIND, late, planned.card))
        return agenda

    def carried_agenda(self) -> list[AgendaItem]:
        """Items earlier months left open, which stay pending until the bank shows them or they are confirmed.

        Planned items come back from any month. Recurring ones only from the previous month, and only when
        the bank can show them on a known day (pattern and day): after that, a missing one is noise, not a debt.
        """
        current = month_cycle(self._today)
        previous = month_cycle(current.start - timedelta(days=1))
        dated = {item.name for item in self.recurring_items() if item.pattern and item.day is not None}
        carried = [item for item in self.pending_agenda(previous) if item.kind != PLANNED_KIND and item.name in dated]
        months = {month_cycle(planned.on) for planned in self._planning.planned if planned.on < current.start}
        for cycle in sorted(months, key=lambda cycle: cycle.start):
            carried.extend(item for item in self.pending_agenda(cycle) if item.kind == PLANNED_KIND)
        return carried

    def open_agenda(self, cycle: Cycle) -> list[AgendaItem]:
        """Pending items of a cycle; the current one also takes what earlier months left open."""
        pending = self.pending_agenda(cycle)
        return [*self.carried_agenda(), *pending] if cycle == month_cycle(self._today) else pending

    def bill_agenda(self, statuses: list[CardStatus], until: date, after: date | None = None) -> list[AgendaItem]:
        """Regular cards count in full right away; legacy cards count in the cycle where each bill closes."""
        agenda: list[AgendaItem] = []
        for status in statuses:
            if not status.legacy and after is not None:
                continue
            for bill in status.payable():
                in_range = bill.closing_date <= until and (after is None or bill.closing_date > after)
                if status.legacy and not in_range:
                    continue
                name = f"{status.nickname} (fatura {month_label(bill.month)})"
                agenda.append(AgendaItem(bill.due_date, name, -bill.amount, "fatura"))
        return agenda

    def reserve_applied(self, cycle: Cycle) -> Decimal:
        return sum(
            (
                -tx.amount
                for tx in self._transactions
                if cycle.start <= tx.date <= cycle.end
                and not self._accounts[tx.account_id].is_card
                and tx.pluggy_category == "Investments"
            ),
            ZERO,
        )

    def spend_date(self, transaction: Transaction, account: Account) -> date:
        """Installments count in the month their bill is due; everything else on the day it happened."""
        card = self._planning.card(account.number)
        if account.is_card and card and is_installment(transaction) and transaction.bill_month:
            return due_date_for(transaction.bill_month, card.due_day, card.closing_day)
        return transaction.date

    def spending_and_reviews(self, cycle: Cycle) -> tuple[dict[str, Decimal], list[ReviewItem]]:
        spending: dict[str, Decimal] = {}
        reviews: list[ReviewItem] = []
        plan_transactions = self.plan_transactions(cycle)
        anticipated = anticipated_installments(self._transactions)
        for tx in self._transactions:
            account = self._accounts[tx.account_id]
            if tx.id in anticipated or self.is_legacy_installment(tx, account) or tx.date > self._today:
                continue
            if not cycle.start <= self.spend_date(tx, account) <= cycle.end:
                continue
            if account.is_card and is_card_payment(tx):
                continue
            if tx.id in plan_transactions:
                continue
            nickname = self.nickname(account)
            result = self._categorizer.categorize(tx, nickname, account.is_card)
            amount = spend_amount(tx, account.is_card)
            if result.needs_review:
                reviews.append(ReviewItem(tx.key, tx.date, nickname, tx.description, amount, direction_of(tx, account.is_card)))
            elif result.category in self._categorizer.variable_categories:
                spending[result.category] = spending.get(result.category, ZERO) + amount
        return spending, reviews

    def budget_total(self, label: str) -> Decimal:
        budget = self._planning.budget_for(label)
        return sum((group.amount for group in budget.limits), ZERO) if budget else ZERO

    def month_flow(self, cycle: Cycle, previous_end: date, statuses: list[CardStatus] | None = None) -> MonthFlow:
        """What a month that has not started yet adds to the cash; legacy card bills count in the month they close."""
        agenda = self.pending_agenda(cycle)
        bills = self.bill_agenda(statuses if statuses is not None else self.card_statuses(), until=cycle.end, after=previous_end)
        return MonthFlow(
            label=cycle.label,
            incomes=sum((item.amount for item in agenda if item.amount > 0 and not item.late), ZERO),
            outflows=-sum((item.amount for item in agenda if item.amount < 0 and item.kind != PLANNED_KIND), ZERO),
            planned=-sum((item.amount for item in agenda if item.kind == PLANNED_KIND), ZERO),
            bills=-sum((item.amount for item in bills), ZERO),
            reserve=self._planning.reserve_for(cycle.label),
            budget=self.budget_total(cycle.label),
        )

    def build(self) -> Painel:
        cycle = month_cycle(self._today)
        statuses = self.card_statuses()
        balance = self.cash_balance()

        agenda = self.open_agenda(cycle)
        # Overdue income stays visible but is not counted: money that did not arrive cannot be spent.
        pending_income = sum((item.amount for item in agenda if item.amount > 0 and not item.late), ZERO)
        pending_outflows = -sum((item.amount for item in agenda if item.amount < 0), ZERO)
        bill_items = self.bill_agenda(statuses, until=cycle.end)
        card_debt = -sum((item.amount for item in bill_items), ZERO)
        reserve = self._planning.reserve_for(cycle.label)
        pending_reserve = max(reserve - self.reserve_applied(cycle), ZERO)
        if pending_reserve > ZERO:
            agenda.append(AgendaItem(cycle.end, "Reserva (caixinha)", -pending_reserve, "reserva"))
        cash_free = balance + pending_income - pending_outflows - card_debt - pending_reserve

        spending, reviews = self.spending_and_reviews(cycle)
        budget = self._planning.budget_for(cycle.label)
        limits: list[LimitUsage] = []
        if budget:
            for group in budget.limits:
                spent = sum((spending.get(category, ZERO) for category in group.categories), ZERO)
                limits.append(LimitUsage(group.name, group.amount, spent))
        limits_free = sum((usage.remaining for usage in limits), ZERO) if budget else None

        upcoming = next_month_cycle(cycle)
        next_flow = self.month_flow(upcoming, previous_end=cycle.end, statuses=statuses)
        next_free = cash_free + next_flow.free
        next_budget = next_flow.budget

        can_spend = cash_free if limits_free is None else min(cash_free, limits_free)
        # Spending now also lowers the next cycle, which must still fund its own category limits.
        can_spend = min(can_spend, next_free - next_budget)
        per_day = (max(can_spend, ZERO) / cycle.days_left(self._today)).quantize(Decimal("0.01"))

        return Painel(
            today=self._today,
            cycle=cycle,
            balance=balance,
            pending_income=pending_income,
            pending_outflows=pending_outflows,
            card_debt=card_debt,
            pending_reserve=pending_reserve,
            cash_free=cash_free,
            limits_free=limits_free,
            next_cycle=NextCycle(upcoming.label, upcoming.start, upcoming.end, next_free, next_budget),
            can_spend=can_spend,
            per_day=per_day,
            agenda=tuple(sorted([*agenda, *bill_items], key=lambda item: item.on)),
            limits=tuple(limits),
            spending=tuple(sorted(spending.items(), key=lambda pair: -pair[1])),
            reviews=tuple(sorted(reviews, key=lambda review: review.on)),
            cards=tuple(statuses),
            orphan_reviews=tuple(self._categorizer.orphan_reviews(self._transactions)),
        )
