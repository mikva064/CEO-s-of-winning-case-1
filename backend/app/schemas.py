"""Схемы запросов и ответов API (Pydantic)."""

import datetime as dt
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, create_model

from app.models import AnimalStatus, DisposalKind, Role, Sex, UltrasoundResult


def as_utc(value: dt.datetime | None) -> dt.datetime | None:
    """SQLite отдаёт время без пояса (это UTC). В ответе API время всегда с поясом."""
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=dt.UTC)
    return value


UtcDateTime = Annotated[dt.datetime, AfterValidator(as_utc)]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


def partial(model: type[BaseModel], name: str) -> type[BaseModel]:
    """Схема для PATCH: те же поля, все необязательные; животное менять нельзя."""
    fields: dict[str, Any] = {
        field_name: (field.annotation | None, None)
        for field_name, field in model.model_fields.items()
        if field_name != "animal_id"
    }
    return create_model(name, **fields)


# ---------- Пользователи ----------


class UserOut(ORM):
    id: int
    username: str
    full_name: str
    role: Role
    is_active: bool


class UserIn(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    full_name: str = Field(min_length=1, max_length=128)
    role: Role
    password: str = Field(min_length=8)


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


# ---------- Справочники ----------


class GroupIn(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    description: str | None = None


class GroupOut(GroupIn, ORM):
    id: int


class BullIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)
    name: str | None = None
    breed: str | None = None
    supplier: str | None = None
    country: str | None = None


class BullOut(BullIn, ORM):
    id: int


# ---------- Животные ----------


class AnimalShort(ORM):
    id: int
    inv_number: int
    inzh: str | None
    name: str | None
    sex: Sex
    status: AnimalStatus


class AnimalIn(BaseModel):
    inv_number: int = Field(gt=0)
    inzh: str | None = Field(default=None, max_length=20)
    name: str | None = None
    sex: Sex
    breed: str | None = None
    birth_date: dt.date | None = None
    mother_id: int | None = None
    father_id: int | None = None
    origin: str | None = None
    origin_country_number: str | None = None
    arrival_date: dt.date | None = None
    group_id: int | None = Field(
        default=None, description="Начальная группа. Дальше группа меняется только перемещением."
    )
    note: str | None = None


# Группа и статус в PATCH не меняются: для этого есть перемещение и выбытие,
# чтобы у каждого изменения была дата и основание.
AnimalPatch = create_model(
    "AnimalPatch",
    **{
        name: (field.annotation | None, None)
        for name, field in AnimalIn.model_fields.items()
        if name != "group_id"
    },
)


class AnimalOut(ORM):
    id: int
    inv_number: int
    inzh: str | None
    name: str | None
    sex: Sex
    breed: str | None
    birth_date: dt.date | None
    mother_id: int | None
    father_id: int | None
    origin: str | None
    origin_country_number: str | None
    arrival_date: dt.date | None
    group: GroupOut | None
    status: AnimalStatus
    note: str | None


class AnimalPage(BaseModel):
    total: int
    items: list[AnimalOut]


# ---------- События ----------


class InseminationIn(BaseModel):
    animal_id: int
    date: dt.date
    bull_id: int | None = None
    bull_raw: str | None = None
    sexed_semen: bool | None = None
    technician: str | None = None
    detection_method: str | None = None
    ultrasound_date: dt.date | None = None
    ultrasound_result: UltrasoundResult | None = None


class InseminationCreate(InseminationIn):
    allow_related: bool = Field(
        default=False,
        description="Осеменить родственным быком несмотря на предупреждение (инбридинг 6,25% и выше)",
    )


class InseminationOut(InseminationIn, ORM):
    id: int
    bull: BullOut | None = None


class CalvingIn(BaseModel):
    animal_id: int
    date: dt.date
    lactation_number: int | None = Field(
        default=None, description="Если не указан — считается по предыдущим отёлам"
    )
    ease: str | None = None
    calf_sex: Sex | None = None
    calf_weight_kg: float | None = Field(default=None, gt=0, lt=100)
    calf_id: int | None = None
    note: str | None = None
    # Регистрация телёнка в реестре вместе с отёлом (мать и отец проставятся сами)
    calf_inv_number: int | None = Field(default=None, gt=0)
    calf_inzh: str | None = None
    calf_name: str | None = None


class CalvingOut(ORM):
    id: int
    animal_id: int
    date: dt.date
    lactation_number: int | None
    ease: str | None
    calf_sex: Sex | None
    calf_weight_kg: float | None
    calf_id: int | None
    note: str | None
    calf: AnimalShort | None = None


CalvingPatch = create_model(
    "CalvingPatch",
    **{
        name: (field.annotation | None, None)
        for name, field in CalvingIn.model_fields.items()
        if name not in ("animal_id", "calf_inv_number", "calf_inzh", "calf_name")
    },
)


class MilkTestIn(BaseModel):
    animal_id: int
    date: dt.date
    milk_kg: float | None = Field(default=None, ge=0, le=120)
    fat_pct: float | None = Field(default=None, ge=0, le=15)
    protein_pct: float | None = Field(default=None, ge=0, le=10)
    scc_thousand: float | None = Field(default=None, ge=0)
    dim: int | None = Field(default=None, ge=0)


class MilkTestOut(MilkTestIn, ORM):
    id: int


class TreatmentIn(BaseModel):
    animal_id: int
    date: dt.date
    diagnosis: str = Field(min_length=1)
    drug: str | None = None
    dose: str | None = None
    route: str | None = None
    course_days: int | None = Field(default=None, ge=1)
    milk_withdrawal_days: int | None = Field(default=None, ge=0)
    veterinarian: str | None = None


class TreatmentOut(TreatmentIn, ORM):
    id: int
    milk_withdrawal_until: dt.date | None


class VetEventIn(BaseModel):
    animal_id: int
    date: dt.date
    event: str = Field(min_length=1)
    product: str | None = None
    batch: str | None = None
    result: str | None = None
    performed_by: str | None = None


class VetEventOut(VetEventIn, ORM):
    id: int


class MovementIn(BaseModel):
    animal_id: int
    date: dt.date
    from_group_id: int | None = Field(default=None, description="Если не указано — текущая группа")
    to_group_id: int
    reason: str | None = None


class MovementOut(MovementIn, ORM):
    id: int
    from_group: GroupOut | None = None
    to_group: GroupOut


class DisposalIn(BaseModel):
    animal_id: int
    date: dt.date
    kind: DisposalKind
    reason: str | None = None
    live_weight_kg: float | None = Field(default=None, gt=0)
    act_number: str | None = None


class DisposalOut(DisposalIn, ORM):
    id: int


# ---------- Журнал изменений ----------


class AuditOut(ORM):
    id: int
    created_at: UtcDateTime
    user_name: str | None
    user_role: str | None
    action: str
    entity: str
    entity_id: int
    animal_id: int | None
    changes: dict


# ---------- Паспорт ----------


class Issue(BaseModel):
    code: str
    severity: Literal["error", "warning"]
    message: str


class LactationOut(BaseModel):
    number: int | None = Field(description="None — дойки до первого известного отёла")
    start_date: dt.date | None
    end_date: dt.date | None
    tests_count: int
    peak_milk_kg: float | None
    avg_milk_kg: float | None
    avg_fat_pct: float | None
    avg_protein_pct: float | None
    avg_scc_thousand: float | None
    yield_305_kg: float | None = Field(description="Оценка удоя за 305 дней по контрольным дойкам")
    tests: list[MilkTestOut]


class TimelineItem(BaseModel):
    date: dt.date
    kind: str
    title: str
    details: str | None = None
    entity_id: int


ReproState = Literal["pregnant", "open", "awaiting_check", "not_inseminated", "not_applicable"]


class PassportOut(BaseModel):
    as_of: dt.date
    animal: AnimalOut
    mother: AnimalShort | None
    father: BullOut | None
    offspring: list[AnimalShort]
    repro_state: ReproState
    expected_calving_date: dt.date | None
    milk_withdrawal_until: dt.date | None = Field(
        description="Если сейчас идёт срок ожидания после лечения — молоко не сдавать до этой даты"
    )
    issues: list[Issue]
    lactations: list[LactationOut]
    inseminations: list[InseminationOut]
    calvings: list[CalvingOut]
    treatments: list[TreatmentOut]
    vet_events: list[VetEventOut]
    movements: list[MovementOut]
    disposal: DisposalOut | None
    timeline: list[TimelineItem]
    history: list[AuditOut]
    # Журналы, скрытые для роли запросившего (permissions.READ_HIDDEN)
    hidden_sections: list[str] = []


class PassportCheck(BaseModel):
    """Результат проверки распечатанного паспорта по QR-коду (доступно без входа)."""

    valid: bool
    message: str
    farm_name: str
    issued_at: dt.datetime | None = None
    data_changed: bool | None = Field(
        default=None, description="После выдачи документа в паспорт вносились записи"
    )
    inzh: str | None = None
    inv_number: int | None = None
    name: str | None = None
    sex: Sex | None = None
    breed: str | None = None
    birth_date: dt.date | None = None
    status: AnimalStatus | None = None
    disposal_date: dt.date | None = None
    disposal_kind: DisposalKind | None = None


# ---------- Сканирование бирки ----------


class AnimalCard(BaseModel):
    """Главное, что нужно увидеть у коровы в коровнике."""

    animal: AnimalOut
    repro_state: ReproState
    expected_calving_date: dt.date | None
    milk_withdrawal_until: dt.date | None
    issues_count: int
    last_events: list[TimelineItem]


class ScanCandidate(BaseModel):
    match: Literal["passport_qr", "inzh_exact", "inv_number", "inzh_suffix", "inzh_fuzzy"]
    confidence: float = Field(description="0–1: насколько уверенно найдено")
    card: AnimalCard


class ScanResult(BaseModel):
    text: str
    digits: list[str] = Field(description="Какие числа удалось выделить из распознанного текста")
    candidates: list[ScanCandidate]


# ---------- Картина по стаду ----------


class GroupSummary(BaseModel):
    group_id: int | None
    group_name: str
    total: int
    females: int
    males: int
    pregnant: int
    open: int
    awaiting_check: int
    incomplete: int


class HerdSummary(BaseModel):
    as_of: dt.date
    total_in_herd: int
    by_status: dict[str, int]
    by_group: list[GroupSummary]
    repro: dict[str, int]
    incomplete_animals: int
    issues_by_code: dict[str, int]
    under_milk_withdrawal: int


class MilkTrendMonth(BaseModel):
    month: str = Field(description="Месяц, ГГГГ-ММ")
    tests: int = Field(description="Контрольных доек за месяц")
    cows: int = Field(description="Разных коров с контрольной дойкой")
    avg_milk_kg: float | None = Field(description="Средний суточный удой, кг (без записей 0 кг)")
    avg_fat_pct: float | None
    avg_protein_pct: float | None
    lab_tests: int = Field(description="Проб с результатом лаборатории (SCC)")
    avg_scc: float | None = Field(description="Средняя соматика, тыс./мл")
    high_scc_share: float | None = Field(description="Доля проб с SCC выше 200 тыс./мл, %")


class MilkTrend(BaseModel):
    as_of: dt.date
    scc_threshold: int
    months: list[MilkTrendMonth]
    months_without_lab: list[str] = Field(description="Месяцы с дойками, но без результатов лаборатории")
    months_without_tests: list[str] = Field(description="Месяцы без единой контрольной дойки")


class IncompleteItem(BaseModel):
    animal: AnimalShort
    group_name: str | None
    issues: list[Issue]


class IncompletePage(BaseModel):
    as_of: dt.date
    total: int
    items: list[IncompleteItem]


class WithdrawalItem(BaseModel):
    animal: AnimalShort
    group_name: str | None
    diagnosis: str
    drug: str | None
    treatment_date: dt.date
    until: dt.date
    days_left: int


class TaskItem(BaseModel):
    kind: Literal["pregnancy_check", "dry_off", "expected_calving"]
    due_date: dt.date
    overdue: bool
    animal: AnimalShort
    group_name: str | None
    message: str


# ---------- Аналитика ----------


class Insight(BaseModel):
    """Вывод из данных одной фразой — для руководителя и для защиты решения."""

    code: str
    severity: Literal["warning", "info"]
    text: str


class RateRow(BaseModel):
    key: str = Field(description="Постоянный код строки (heifer, cow_1, uterine…) или имя из данных")
    value: str = Field(description="Подпись на языке запроса")
    inseminations: int
    checked: int = Field(description="Осеменения с результатом УЗИ")
    pregnant: int
    rate_pct: float | None = Field(description="Стельность, % от проверенных")
    ci_low_pct: float | None = Field(description="Нижняя граница 95% доверительного интервала")
    ci_high_pct: float | None
    flag: Literal["below", "above"] | None = Field(
        description="Достоверно ниже/выше средней по ферме (интервал не задевает среднюю)"
    )


class Breakdown(BaseModel):
    key: str
    title: str
    rows: list[RateRow]


class IntervalCount(BaseModel):
    key: Literal["under_18", "normal", "irregular", "missed", "over_48"]
    label: str
    count: int


class ReproductionOverall(BaseModel):
    inseminations: int
    checked: int
    pregnant: int
    rate_pct: float | None
    heifers_rate_pct: float | None
    cows_rate_pct: float | None
    inseminations_per_pregnancy: float | None = Field(description="Индекс осеменения: доз на одну стельность")
    conceptions: int
    days_open_median: int | None = Field(description="Сервис-период (отёл → плодотворное осеменение), медиана")
    days_open_avg: float | None
    days_open_over_150_pct: float | None
    first_service_dim_median: int | None = Field(description="Дней от отёла до первого осеменения, медиана")
    return_intervals: list["IntervalCount"] = Field(description="Через сколько дней повторяли осеменение")
    missed_heat_pct: float | None = Field(description="Доля повторных осеменений через 36–48 дней")


class ReproductionReport(BaseModel):
    as_of: dt.date
    date_from: dt.date | None
    date_to: dt.date
    overall: ReproductionOverall
    breakdowns: list[Breakdown]
    insights: list[Insight]


class RepeatBreederItem(BaseModel):
    animal: AnimalShort
    group_name: str | None
    failed_in_row: int
    inseminations_in_cycle: int
    last_calving_date: dt.date | None
    days_since_calving: int | None
    last_insemination_date: dt.date
    last_result: UltrasoundResult | None
    bulls: list[str]
    diagnoses_since_calving: list[str]
    recommendation: str
    cull_candidate: bool


class RepeatBreedersReport(BaseModel):
    as_of: dt.date
    min_failures: int
    total: int
    cull_candidates: int
    items: list[RepeatBreederItem]


class MastitisEvidence(BaseModel):
    """Как соматика предсказывала мастит на этой ферме (по всей истории)."""

    horizon_days: int
    tests: int
    mastitis_cases: int
    rate_normal_pct: float | None = Field(description="Мастит в ближайшие дни после дойки с соматикой ≤200")
    rate_above_200_pct: float | None
    rate_above_400_pct: float | None
    risk_ratio_above_400: float | None
    cases_with_prior_test: int
    cases_warned_pct: float | None = Field(description="Доля маститов, перед которыми соматика уже была >200")
    milk_loss_kg_above_400: float | None


class MastitisRiskItem(BaseModel):
    animal: AnimalShort
    group_name: str | None
    level: Literal["high", "medium"]
    test_date: dt.date
    scc_thousand: float
    prev_scc_thousand: float | None
    milk_kg: float | None
    prev_milk_kg: float | None
    mastitis_cases: int
    last_mastitis_date: dt.date | None
    reason: str
    recommendation: str


class MastitisRiskReport(BaseModel):
    as_of: dt.date
    thresholds: dict[str, int]
    high: int
    medium: int
    evidence: MastitisEvidence
    insights: list[Insight]
    items: list[MastitisRiskItem]


# ---------- Подбор быка ----------


BreedingRisk = Literal["ok", "caution", "forbidden"]


class RelatedBull(BaseModel):
    relation: str | None
    inbreeding_pct: float = Field(description="Коэффициент инбридинга телёнка, %")
    risk: BreedingRisk


class PedigreeBull(BaseModel):
    bull: BullOut
    generation: int = Field(description="1 — отец, 2 — отец матери, 3 — отец бабушки…")
    relation: str


class ForbiddenBull(BaseModel):
    bull: BullOut
    relation: str
    inbreeding_pct: float


class BullOption(BaseModel):
    bull: BullOut
    risk: BreedingRisk = Field(description="forbidden — инбридинг 6,25% и выше; caution — дальнее родство")
    allowed: bool
    relation: str | None
    inbreeding_pct: float
    beef_bull: bool = Field(description="Мясная порода: телята на откорм, не на ремонт стада")
    conception_rate_pct: float | None = Field(description="Стельность от этого быка на ферме")
    inseminations_checked: int
    conception_flag: Literal["below", "above"] | None
    daughters_with_milk: int
    daughters_avg_milk_kg: float | None = Field(description="Средний суточный удой дочерей в 1-ю лактацию")
    daughters_milk_diff_kg: float | None = Field(description="Разница с первотёлками стада")
    reasons: list[str]


class BullAdvice(BaseModel):
    animal: AnimalShort
    breed: str | None
    pedigree_bulls: list[PedigreeBull]
    herd_first_lactation_milk_kg: float | None
    recommended: BullOption | None
    options: list[BullOption]
    message: str


class BreedingPlanItem(BaseModel):
    animal: AnimalShort
    group_name: str | None
    category: Literal["heifer", "cow"]
    category_label: str
    repro_state: str
    recommended: BullOut | None
    recommended_reasons: list[str]
    alternatives: list[BullOut]
    forbidden: list[ForbiddenBull]


class BreedingPlan(BaseModel):
    as_of: dt.date
    total: int
    with_forbidden_bulls: int
    load_by_bull: dict[str, int] = Field(description="Сколько животных рекомендовано на каждого быка (код)")
    items: list[BreedingPlanItem]


class InbredAnimal(BaseModel):
    animal: AnimalShort
    birth_date: dt.date | None
    father: BullOut | None
    inbreeding_pct: float
    note: str


class InbreedingReport(BaseModel):
    as_of: dt.date
    inseminations: int
    related_inseminations: int
    related_by_relation: dict[str, int] = Field(description="Ключ: father, dam_sire, granddam_sire…")
    related_pregnant_by_relation: dict[str, int]
    relation_labels: dict[str, str] = Field(description="Подписи ключей на языке запроса")
    inbred_animals: int
    inbred_in_herd: int
    items: list[InbredAnimal]
    insights: list[Insight]


class AnalyticsOverview(BaseModel):
    as_of: dt.date
    reproduction: ReproductionOverall
    repeat_breeders: int
    cull_candidates: int
    mastitis_high: int
    mastitis_medium: int
    mastitis_evidence: MastitisEvidence
    insights: list[Insight]


# ---------- ИИ-ассистент ----------


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class AssistantRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class DraftField(BaseModel):
    label: str
    value: str


class RecordDraft(BaseModel):
    """Черновик записи. Ассистент ничего не сохраняет сам: человек проверяет и нажимает «Сохранить»,
    после чего фронтенд отправляет `payload` в обычный эндпоинт журнала (с проверкой роли и журналом изменений)."""

    kind: str
    title: str
    method: Literal["POST", "PATCH"]
    endpoint: str
    payload: dict[str, Any]
    animal: AnimalShort
    fields: list[DraftField]
    warnings: list[str] = Field(default_factory=list)


class AssistantReply(BaseModel):
    reply: str
    drafts: list[RecordDraft] = Field(default_factory=list)
    animals: list[AnimalShort] = Field(default_factory=list, description="Животные, о которых шла речь (для ссылок на паспорт)")
    tools_used: list[str] = Field(default_factory=list)
    model: str


class AssistantStatus(BaseModel):
    llm_ready: bool
    model: str
    model_installed: bool
    speech_ready: bool
    speech_model: str


class Transcript(BaseModel):
    text: str
    language: str
    seconds: float
