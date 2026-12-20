"""Tests unitarios (TDD) para la preparación offline de las 200 órdenes de HW3."""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from prepare_orders import (
    NEGATIVE_CLAUSE,
    PNG_END,
    build_orders,
    describe_hero_subject,
    is_complete_png,
    make_order_brief,
    missing_orders,
    split_into_shards,
)


def _sample_png_bytes(size: tuple[int, int] = (512, 512)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=(30, 80, 140)).save(buf, format="PNG")
    return buf.getvalue()


def test_build_orders_produces_200_valid_unique_rows():
    raw_csv = HERE / "kids_raw_200.csv"
    orders = build_orders(raw_csv)

    assert len(orders) == 200
    expected_ids = [f"k{i:02d}" for i in range(1, 201)]
    assert [o["id"] for o in orders] == expected_ids

    required = ("id", "name", "age", "wishlist", "wish", "greeting", "prompt")
    for order in orders:
        assert tuple(order.keys()) == required
        age = int(order["age"])
        assert 1 <= age <= 18
        for field in required:
            assert order[field].strip(), f"Campo vacío {field} en {order['id']}"
        assert NEGATIVE_CLAUSE in order["prompt"]


def test_describe_hero_subject_handles_abstract_and_multi_item_wishlists():
    assert "fabric" in describe_hero_subject("patterns")
    assert "spool" in describe_hero_subject("filament")
    assert "computer" in describe_hero_subject("design software")
    assert "interlocking" in describe_hero_subject("Lego set")
    # En wishlists con comas selecciona UN SOLO objeto héroe físico (sin texto en portada)
    assert describe_hero_subject(
        "microphone, music player, riding boots, Lego set"
    ) == "microphone"
    assert describe_hero_subject(
        "recipe book, tackle box, Superhero action figures, Train set"
    ) == "tackle box"
    assert describe_hero_subject("a telescope") == "a telescope"


def test_make_order_brief_includes_must_show_and_must_not_show():
    order = {
        "id": "k01",
        "name": "Emma",
        "age": "7",
        "wishlist": "a telescope",
        "wish": "Dear Emma...",
        "greeting": "Merry Christmas, Emma!",
        "prompt": f"Scene with a telescope. {NEGATIVE_CLAUSE}",
    }
    brief = make_order_brief(order)
    assert "Must show:" in brief
    assert "a telescope" in brief
    assert "Must not show:" in brief
    assert "real human people" in brief.lower()
    assert "human faces" in brief.lower()
    assert "logos" in brief.lower()


def test_split_into_shards_and_missing_orders_guarantee_zero_overlap():
    orders = build_orders(HERE / "kids_raw_200.csv")
    shards = split_into_shards(orders, shard_size=25)

    assert len(shards) == 8
    assert all(len(s) == 25 for s in shards)
    flat_ids = [o["id"] for s in shards for o in s]
    assert len(set(flat_ids)) == 200
    assert flat_ids == [o["id"] for o in orders]

    # Simula que k01..k05 ya están guardadas en S3 con PNG íntegro
    completed = {"k01", "k02", "k03", "k04", "k05"}
    rem = missing_orders(shards[0], completed)
    assert len(rem) == 20
    assert {o["id"] for o in rem}.isdisjoint(completed)
    assert rem[0]["id"] == "k06"
    assert rem[-1]["id"] == "k25"


def test_is_complete_png_validates_iend_size_and_corruption():
    valid = _sample_png_bytes((512, 512))
    assert valid.endswith(PNG_END)
    assert is_complete_png(valid, expected_size=(512, 512)) is True

    # Truncado (sin marcador final IEND)
    assert is_complete_png(valid[:-12], expected_size=(512, 512)) is False
    # Tamaño incorrecto
    wrong_size = _sample_png_bytes((256, 256))
    assert is_complete_png(wrong_size, expected_size=(512, 512)) is False
    # Bytes corruptos / vacíos
    assert is_complete_png(b"not a png", expected_size=(512, 512)) is False
    assert is_complete_png(b"", expected_size=(512, 512)) is False


def test_written_csv_format_is_readable_by_dict_reader(tmp_path):
    from prepare_orders import write_orders_csv

    orders = build_orders(HERE / "kids_raw_200.csv")[:5]
    out = tmp_path / "sample.csv"
    write_orders_csv(out, orders)
    with out.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows == orders
