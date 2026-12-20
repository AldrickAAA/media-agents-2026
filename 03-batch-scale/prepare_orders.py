"""Preparación y validación offline de las 200 órdenes de Homework 3 ($0 GPU).

Todo vive dentro del repositorio `media-agents-2026`:
- Lee `03-batch-scale/kids_raw_200.csv`
- Escribe `03-batch-scale/orders_200.csv` (compatible con `batch_inference.py`)
- Escribe los 8 shards temporales en `outputs/hw3/shards/group-01.csv` .. `group-08.csv`
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent
RAW_CSV = HERE / "kids_raw_200.csv"
OUTPUT_CSV = HERE / "orders_200.csv"
SHARDS_DIR = REPO_ROOT / "outputs" / "hw3" / "shards"

ORDER_FIELDS = ("id", "name", "age", "wishlist", "wish", "greeting", "prompt")
NEGATIVE_CLAUSE = (
    "No real human people, no human faces, no text, no letters, no signatures, "
    "no logos, no brand names."
)
PNG_END = bytes.fromhex("00000000 49454e44 ae426082")

# Mapeo visual para términos abstractos o con marcas registradas del CSV original.
ABSTRACT_VISUAL_MAP = {
    "patterns": "neatly folded colorful patterned craft fabric sheets and templates",
    "filament": "colorful 3D printer filament spools neatly stacked with ribbons",
    "design software": "a glowing laptop computer displaying abstract colorful geometric shapes",
    "tracks": "curved wooden and plastic toy racing tracks neatly arranged",
    "lego set": "colorful interlocking plastic toy building bricks",
}

# Términos propensos a generar texto/letras o pantallas difíciles en 512x512.
DEPRIORITIZED_TERMS = ("book", "diary", "journal", "software", "chart", "video games")


def describe_hero_subject(wishlist: str) -> str:
    """Selecciona un único objeto héroe visual y limpio del wishlist."""
    raw = wishlist.strip()
    lower = raw.lower()
    if lower in ABSTRACT_VISUAL_MAP:
        return ABSTRACT_VISUAL_MAP[lower]
    if "," in raw:
        items = [item.strip() for item in raw.split(",") if item.strip()]
        preferred = [
            item
            for item in items
            if not any(term in item.lower() for term in DEPRIORITIZED_TERMS)
        ]
        chosen = preferred[0] if preferred else items[0]
        return ABSTRACT_VISUAL_MAP.get(chosen.lower(), chosen)
    return raw


def build_prompt(wishlist: str) -> str:
    """Genera un prompt limpio de estudio/escaparate para Sana sin personas ni texto."""
    hero = describe_hero_subject(wishlist)
    return (
        "Clean commercial studio product photography, centered editorial composition. "
        f"The hero object: {hero}, placed on a warm light-oak wooden surface with a soft neutral "
        "background and gentle bokeh. Soft natural daylight from the side, crisp focus, high-detail "
        "materials, uncluttered frame, showcase aesthetic. "
        f"{NEGATIVE_CLAUSE}"
    )


def build_orders(raw_csv: Path = RAW_CSV) -> list[dict[str, str]]:
    """Lee el CSV base y devuelve las 200 órdenes validadas con todos los campos del worker."""
    with raw_csv.open(newline="", encoding="utf-8") as fh:
        raw_rows = list(csv.DictReader(fh))

    orders: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for row in raw_rows:
        order_id = row["id"].strip()
        name = row["name"].strip()
        age_int = int(row["age"].strip())
        wishlist = row["wishlist"].strip()
        if not order_id or order_id in seen_ids:
            raise ValueError(f"ID inválido o duplicado: {order_id!r}")
        if not name:
            raise ValueError(f"Nombre vacío en {order_id}")
        if not 1 <= age_int <= 18:
            raise ValueError(f"Edad fuera de rango (1..18) en {order_id}: {age_int}")
        if not wishlist:
            raise ValueError(f"Wishlist vacío en {order_id}")
        seen_ids.add(order_id)

        wish = (
            f"Dear {name}, at {age_int} you are full of wonder. "
            f"I heard you wished for {wishlist}, and my elves are already busy. Merry Christmas!"
        )
        greeting = f"Merry Christmas, {name}! Santa heard you wished for {wishlist}."
        orders.append(
            {
                "id": order_id,
                "name": name,
                "age": str(age_int),
                "wishlist": wishlist,
                "wish": wish,
                "greeting": greeting,
                "prompt": build_prompt(wishlist),
            }
        )
    return orders


def make_order_brief(order: dict[str, str]) -> str:
    """Construye el brief objetivo de estudio limpio para `review_picture`."""
    hero = describe_hero_subject(order["wishlist"])
    return (
        "Clean commercial studio product showcase image. "
        f"Scene: {order['prompt']}\n"
        f"Must show: {hero} clearly visible as the main centered subject on a clean surface.\n"
        "Must not show: real human people, human faces, readable text, letters, "
        "signatures, logos or brand names."
    )


def split_into_shards(
    orders: list[dict[str, str]], shard_size: int = 25
) -> list[list[dict[str, str]]]:
    """Divide las órdenes en grupos disjuntos de tamaño máximo `shard_size`."""
    if shard_size < 1:
        raise ValueError("shard_size debe ser >= 1")
    return [orders[i : i + shard_size] for i in range(0, len(orders), shard_size)]


def missing_orders(
    shard: list[dict[str, str]], completed_ids: set[str]
) -> list[dict[str, str]]:
    """Devuelve solo las órdenes de un shard cuyo ID aún no tiene PNG íntegro en S3."""
    return [order for order in shard if order["id"] not in completed_ids]


def is_complete_png(data: bytes, expected_size: tuple[int, int] = (512, 512)) -> bool:
    """Verifica marcador final IEND, formato PNG, dimensiones exactas y decodificación."""
    if not data or not data.endswith(PNG_END):
        return False
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.format != "PNG" or image.size != expected_size:
                return False
            image.verify()
        with Image.open(io.BytesIO(data)) as image:
            image.load()
    except (OSError, ValueError, SyntaxError):
        return False
    return True


def write_orders_csv(path: Path, orders: list[dict[str, str]]) -> None:
    """Escribe una lista de órdenes en CSV UTF-8 con el encabezado esperado por el worker."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(ORDER_FIELDS))
        writer.writeheader()
        writer.writerows(orders)


def main() -> None:
    orders = build_orders(RAW_CSV)
    write_orders_csv(OUTPUT_CSV, orders)
    shards = split_into_shards(orders, shard_size=25)
    for idx, shard in enumerate(shards, start=1):
        write_orders_csv(SHARDS_DIR / f"group-{idx:02d}.csv", shard)
    print(f"Órdenes generadas: {len(orders)} -> {OUTPUT_CSV.name}")
    print(f"Shards temporales: {len(shards)} grupos de 25 -> outputs/hw3/shards/")


if __name__ == "__main__":
    main()
