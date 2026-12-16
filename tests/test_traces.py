"""Проверки состояния экземпляров и происхождения событий в Atlas DSL 0.1."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.atlas import AtlasError, load


MODEL = """atlas "0.1"
product Dispatch "Отправка заказов"
input Begin "Открыть партию"
input Permit "Разрешить отгрузку"
event Audit "Партия зарегистрирована"
event Prepare "Собрать посылки"
event Release "Передать посылки курьеру"

module Batch "Партия" {
    initial New "Создана"
    state Open "Открыта"
    final Approved "Одобрена"
    transition begin New -> Open on Begin emit Audit, Prepare
    transition approve Open -> Approved on Permit emit Release
}

module Parcel "Посылка" {
    initial Empty "Ожидает сборки"
    state Packed "Собрана"
    final Shipped "Отправлена"
    transition pack Empty -> Packed on Prepare
    transition send Packed -> Shipped on Release
}
"""

SCENARIO = """
scenario two_parcels "Две посылки" {
    priority high
    given "В одной партии две посылки"
    use batch: Batch
    use a: Parcel
    use b: Parcel
    step opened: batch.begin
    step packed_a: a.pack via opened
    step allowed: batch.approve
    step packed_b: b.pack via opened
    step sent_b: b.send via allowed
    step sent_a: a.send via allowed
    expect both "Обе посылки отправлены"
}
"""


class TraceTests(unittest.TestCase):
    def validate(self, source):
        with TemporaryDirectory() as directory:
            Path(directory, "dispatch.atlas").write_text(source, encoding="utf-8")
            return load(Path(directory))

    def test_independent_instances_and_delayed_fanout(self):
        # Один шаг публикует два события. Оба экземпляра получают второе
        # событие, причём b обрабатывает его уже после выдачи разрешения.
        self.validate(MODEL + SCENARIO)

    def test_packing_a_does_not_enable_shipping_b(self):
        without_b = SCENARIO.replace("step packed_b: b.pack via opened", "")
        with self.assertRaises(AtlasError):
            self.validate(MODEL + without_b)

    def test_same_instance_cannot_pack_twice(self):
        with self.assertRaises(AtlasError):
            self.validate(MODEL + SCENARIO.replace("b.pack", "a.pack"))

    def test_via_identifies_a_specific_earlier_publication(self):
        for before, after in [
            ("b.pack via opened", "b.pack"),                # Нет источника.
            ("b.pack via opened", "b.pack via allowed"),    # Другое событие.
            ("b.send via allowed", "b.send via packed_b"),  # Ничего не опубликовано.
            ("batch.approve", "batch.approve via opened"),  # Внешний ввод.
        ]:
            with self.subTest(after=after), self.assertRaises(AtlasError):
                self.validate(MODEL + SCENARIO.replace(before, after))

    def test_future_publication_cannot_trigger_an_earlier_step(self):
        # У обоих автоматов порядок локальных переходов остаётся корректным.
        early = SCENARIO.replace("step allowed: batch.approve", "").replace(
            "step sent_a:", "step allowed: batch.approve\n    step sent_a:"
        )
        with self.assertRaises(AtlasError):
            self.validate(MODEL + early)

    def test_state_and_step_ids_are_local_to_each_scenario(self):
        another = SCENARIO.replace("two_parcels", "another_batch")
        self.validate(MODEL + SCENARIO + another)
        broken = another.replace("step opened:", "step reopened:")
        with self.assertRaises(AtlasError):
            self.validate(MODEL + SCENARIO + broken)

    def test_emit_only_distinct_internal_events(self):
        for emissions in ["Begin, Prepare", "Prepare, Prepare"]:
            with self.subTest(emissions=emissions), self.assertRaises(AtlasError):
                self.validate(MODEL.replace("Audit, Prepare", emissions) + SCENARIO)
