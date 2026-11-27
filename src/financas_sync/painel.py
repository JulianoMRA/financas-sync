import calendar
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from financas_sync.bills import CardStatus, card_status, is_card_payment
from financas_sync.categorize import Categorizer, direction_of, spend_amount
from financas_sync.domain import Account, Bill, Transaction, month_label
from financas_sync.planning import INCOME, Planning, Recurring

ZERO = Decimal("0.00")
CYCLE_DETECTION_WINDOW = timedelta(days=35)
REALIZED_LOOKBACK = timedelta(days=7)
OVERDUE_GRACE = timedelta(days=10)
AMOUNT_TOLERANCE = Decimal("0.10")
MID_MONTH = 15


@dataclass(frozen=True)
class Cycle:
    start: date
    end: date
    label: str
    detected: bool

    def days_left(self, today: date) -> int:
        return max((self.end - today).days + 1, 1)


@dataclass(frozen=True)
class AgendaItem:
    on: date
    name: str
    amount: Decimal
    kind: str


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


def clamped_date(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


def cycle_end_for(start: date, expected_day: int) -> date:
    year, month = add_months(start.year, start.month, 0 if start.day < MID_MONTH else 1)
    return clamped_date(year, month, expected_day) - timedelta(days=1)


def find_cycle(today: date, income_dates: list[date], expected_day: int) -> Cycle:
    recent = [day for day in income_dates if today - CYCLE_DETECTION_WINDOW < day <= today]
    if recent:
        start, detected = max(recent), True
    else:
        candidate = clamped_date(today.year, today.month, expected_day)
        if candidate > today:
            candidate = clamped_date(*add_months(today.year, today.month, -1), expected_day)
        start, detected = candidate, False
    end = max(cycle_end_for(start, expected_day), today)
    return Cycle(start, end, end.strftime("%Y-%m"), detected)


def following_cycle(cycle: Cycle, expected_day: int) -> Cycle:
    start = cycle.end + timedelta(days=1)
    end = cycle_end_for(start, expected_day)
    return Cycle(start, end, end.strftime("%Y-%m"), False)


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


def matches_pattern(item: Recurring, transaction: Transaction, is_card: bool) -> bool:
    if not item.pattern or re.search(item.pattern, transaction.searchable_text, re.IGNORECASE) is None:
        return False
    if direction_of(transaction, is_card) != item.direction:
        return False
    return abs(abs(transaction.amount) - item.amount) <= item.amount * AMOUNT_TOLERANCE


def is_realized(
    item: Recurring,
    on: date,
    candidates: list[tuple[Transaction, bool]],
    today: date,
    cycle_start: date,
) -> bool:
    if not item.pattern:
        return on < today
    # Past the grace period, a dated item that is still missing most likely arrived lumped with something else.
    # Items without a day have no due date to be late from, so they stay pending until they show up.
    if item.day is not None and on < today - OVERDUE_GRACE:
        return True
    earliest = on - REALIZED_LOOKBACK if item.day is not None else cycle_start
    return any(tx.date >= earliest and matches_pattern(item, tx, is_card) for tx, is_card in candidates)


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
    ) -> None:
        self._accounts = {account.id: account for account in accounts}
        self._transactions = transactions
        self._bills = bills
        self._planning = planning
        self._categorizer = categorizer
        self._today = today

    def nickname(self, account: Account) -> str:
        return self._planning.nickname(account.name, account.number)

    def is_legacy_card(self, account: Account) -> bool:
        card = self._planning.card(account.number)
        return bool(account.is_card and card and card.legacy)

    def cycle_start_dates(self) -> list[date]:
        starters = [income for income in self._planning.incomes if income.starts_cycle and income.pattern]
        return [
            tx.date
            for tx in self._transactions
            if not self._accounts[tx.account_id].is_card
            and tx.amount > 0
            and any(matches_pattern(income, tx, is_card=False) for income in starters)
        ]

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

    def pending_agenda(self, cycle: Cycle, include_cycle_starter: bool) -> list[AgendaItem]:
        in_cycle = [
            (tx, self._accounts[tx.account_id].is_card)
            for tx in self._transactions
            if cycle.start - REALIZED_LOOKBACK <= tx.date <= cycle.end
        ]
        agenda: list[AgendaItem] = []
        for item in self.recurring_items():
            if item.starts_cycle:
                if include_cycle_starter and item.active_in(cycle.label):
                    agenda.append(AgendaItem(cycle.start, item.name, signed(item), item.direction))
                continue
            for on in occurrences(item, cycle):
                if not is_realized(item, on, in_cycle, self._today, cycle.start):
                    agenda.append(AgendaItem(on, item.name, signed(item), item.direction))
        for planned in self._planning.planned:
            if max(cycle.start, self._today) <= planned.on <= cycle.end:
                agenda.append(AgendaItem(planned.on, planned.name, -planned.amount, "planejado"))
        return agenda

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

    def spending_and_reviews(self, cycle: Cycle) -> tuple[dict[str, Decimal], list[ReviewItem]]:
        spending: dict[str, Decimal] = {}
        reviews: list[ReviewItem] = []
        planned_items = [*self._planning.incomes, *self._planning.outflows, *self._planning.subscriptions]
        for tx in self._transactions:
            account = self._accounts[tx.account_id]
            if not cycle.start <= tx.date <= self._today or self.is_legacy_card(account):
                continue
            if account.is_card and is_card_payment(tx):
                continue
            if any(matches_pattern(item, tx, account.is_card) for item in planned_items):
                continue
            nickname = self.nickname(account)
            result = self._categorizer.categorize(tx, nickname, account.is_card)
            amount = spend_amount(tx, account.is_card)
            if result.needs_review:
                reviews.append(ReviewItem(tx.key, tx.date, nickname, tx.description, amount))
            elif result.category in self._categorizer.variable_categories:
                spending[result.category] = spending.get(result.category, ZERO) + amount
        return spending, reviews

    def build(self) -> Painel:
        expected_day = self._planning.expected_cycle_day
        cycle = find_cycle(self._today, self.cycle_start_dates(), expected_day)
        statuses = self.card_statuses()
        balance = sum((a.balance for a in self._accounts.values() if not a.is_card), ZERO)

        agenda = self.pending_agenda(cycle, include_cycle_starter=False)
        pending_income = sum((item.amount for item in agenda if item.amount > 0), ZERO)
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

        upcoming = following_cycle(cycle, expected_day)
        next_agenda = self.pending_agenda(upcoming, include_cycle_starter=True)
        next_bills = self.bill_agenda(statuses, until=upcoming.end, after=cycle.end)
        next_free = (
            cash_free
            + sum((item.amount for item in [*next_agenda, *next_bills]), ZERO)
            - self._planning.reserve_for(upcoming.label)
        )

        next_budget_plan = self._planning.budget_for(upcoming.label)
        next_budget = sum((group.amount for group in next_budget_plan.limits), ZERO) if next_budget_plan else ZERO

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
        )
