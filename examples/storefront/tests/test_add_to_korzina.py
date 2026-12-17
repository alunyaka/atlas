"""Локальный пример проверки контракта корзины на тестовой БД.

Иллюстрирует маркер Atlas. Не обращается к магазину или внешним сервисам.
"""

import sqlite3
from contextlib import closing


def setup_market(db):
    db.executescript("""
        ATTACH DATABASE ':memory:' AS market;
        CREATE TABLE market.goods (
            id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            stock INTEGER NOT NULL
        );
        CREATE TABLE market.korzina (
            buyer TEXT NOT NULL,
            goods INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            PRIMARY KEY (buyer, goods)
        );
    """)
    db.executemany(
        "INSERT INTO market.goods (id, title, stock) VALUES (?, ?, ?)",
        [
            (12, "Чайник", 2),
            (17, "Чашка", 3),
            (25, "Тарелка", 0),
        ],
    )


def test_add_to_korzina():
    """Проверяем выбор товара и количество в новой позиции."""
    buyer = "anna"
    goods_id = 17
    with closing(sqlite3.connect(":memory:")) as db:
        setup_market(db)
        # У покупателя пока нет товаров в корзине.
        before = db.execute(
            "SELECT count(*) FROM market.korzina WHERE buyer = ?",
            (buyer,),
        ).fetchone()
        assert before == (0,)

        # Открываем карточку товара.
        product = db.execute(
            "SELECT id, title, stock FROM market.goods WHERE id = ?",
            (goods_id,),
        ).fetchone()
        assert product is not None
        assert product[1] == "Чашка"
        assert product[2] > 0

        # Имитируем запись позиции после нажатия «В корзину».
        with db:
            db.execute(
                "INSERT INTO market.korzina (buyer, goods, quantity) VALUES (?, ?, ?)",
                (buyer, product[0], 1),
            )

        # Проверяем результат для текущего покупателя.
        rows = db.execute(
            "SELECT goods, quantity FROM market.korzina WHERE buyer = ?",
            (buyer,),
        ).fetchall()
        assert len(rows) == 1
        item, quantity = rows[0]
        # item
        assert item == goods_id
        # quantity
        assert quantity == 1
