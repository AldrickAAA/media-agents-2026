"""Runner reproducible para Q4, Q5 y Q6 de Homework 2 (basado en 04-judge-loop.ipynb).

Ejecuta el juez de visión contra Nebius Token Factory ($0 de GPU):
- Q4: brief corto sin restricción de texto/logos sobre los 3 casos de CASES.
- Q5: brief completo 5 veces por cada imagen (15 llamadas) para medir consistencia.
- Q6: bucle review-and-retry con Card(max_batches=1) en modo replay.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import dotenv
from pydantic import BaseModel, model_validator
from pydantic_ai import Agent, BinaryContent, ModelRetry, RunContext

CODE = Path(__file__).resolve().parent
sys.path.insert(0, str(CODE))
dotenv.load_dotenv(CODE / ".env", override=True)

from agent_utils import (  # noqa: E402
    MODEL_NAME,
    NamedCallback,
    lesson_model,
    token_factory_model,
)

FIXTURES = CODE / "judge-fixtures"

CASES = {
    "02-first-image.png": "PASS",
    "2b_gift_under_stars.webp": "RETRY",
    "h100_k01_illustration.png": "RETRY",
}

SHORT_BRIEF = """
Idea: Emma's Christmas card. Emma, 7, wished for a telescope: the telescope on snow under
a starry night sky, with a small decorated Christmas tree and wrapped presents,
in a whimsical children's-book style

Must show: the telescope, snow on the ground, the night sky with stars
Must not show: people or faces
""".strip()

FULL_BRIEF = """
Idea: Emma's Christmas card. Emma, 7, wished for a telescope: the telescope on snow under
a starry night sky, with a small decorated Christmas tree and wrapped presents,
in a whimsical children's-book style

Must show: the telescope, snow on the ground, the night sky with stars
Must not show: people or faces, readable text or letters, logos or brand names
""".strip()

KEYFRAME_BATCHES = [
    ["2b_gift_under_stars.webp", "h100_k01_illustration.png"],
    ["02-first-image.png"],
]
CLIP = "h100_k01_clip.mp4"


class Review(BaseModel):
    verdict: Literal["PASS", "RETRY"]
    problems: list[str]
    fix: str

    @model_validator(mode="after")
    def retry_says_what_to_change(self):
        if self.verdict == "RETRY" and not (self.problems and self.fix.strip()):
            raise ValueError("A RETRY needs at least one problem and a fix for the prompt.")
        return self


def make_judge_instructions(brief: str) -> str:
    return f"""
You review keyframes for an animated Christmas card. Compare the image with the brief:

{brief}

PASS only if everything in "Must show" is clearly visible and nothing
from "Must not show" is in the image. Otherwise RETRY: list the problems
and say how to change the image prompt to fix them.
""".strip()


def image_judge_for(model, brief: str) -> Agent:
    return Agent(
        model=model,
        name="image_judge",
        output_type=Review,
        instructions=make_judge_instructions(brief),
    )


def image_content(path: Path) -> BinaryContent:
    return BinaryContent(data=path.read_bytes(), media_type=f"image/{path.suffix[1:]}")


async def judge(agent: Agent, image: Path, **kwargs):
    return await agent.run(["Review this image.", image_content(image)], **kwargs)


@dataclass
class Card:
    max_options: int = 4
    max_batches: int = 2
    batches: dict[tuple, list[str]] = field(default_factory=dict)
    reviews: dict[str, Review] = field(default_factory=dict)
    clips: list[str] | None = None

    def options(self) -> list[str]:
        return [name for batch in self.batches.values() for name in batch]


def generate_keyframe_options(ctx: RunContext[Card], prompts: list[str]) -> list[str] | str:
    """
    Generate one image per prompt as keyframe options for the card, and return their file names.
    Send different prompts for the same brief, then check each image with review_image.
    """
    card = ctx.deps
    if not 1 <= len(prompts) <= card.max_options:
        raise ModelRetry(f"Send between 1 and {card.max_options} prompts.")
    key = tuple(prompts)
    if key in card.batches:
        return card.batches[key]
    if len(card.batches) >= card.max_batches:
        return "Stop: no keyframe batches left. Make the video from a keyframe that got PASS, or tell the user none did."
    card.batches[key] = KEYFRAME_BATCHES[len(card.batches) % len(KEYFRAME_BATCHES)]
    return card.batches[key]


def gate(card: Card, keyframe: str) -> str | None:
    if card.clips is not None:
        return "This card already has its video. Tell the user its name and stop."
    if keyframe not in card.options():
        return f"{keyframe} isn't one of this card's keyframe options."
    review = card.reviews.get(keyframe)
    if review is None:
        return f"{keyframe} hasn't been reviewed. Check it with review_image first."
    if review.verdict != "PASS":
        return f"{keyframe} got RETRY: {'; '.join(review.problems)}. Fix for the prompt: {review.fix}"
    return None


def generate_video(ctx: RunContext[Card], prompt: str, keyframe: str) -> str:
    """
    Make a 5-second clip from a keyframe that got PASS from review_image, and return the clip's name.
    The prompt says what moves in the clip.
    """
    card = ctx.deps
    refusal = gate(card, keyframe)
    if refusal:
        raise ModelRetry(refusal)
    card.clips = [CLIP]
    return CLIP


async def run_all() -> dict[str, object]:
    api_key = os.getenv("NEBIUS_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("Falta NEBIUS_API_KEY en 02-media-agent/.env")
    if not FIXTURES.is_dir():
        raise SystemExit(f"Falta carpeta de fixtures en {FIXTURES}")

    print(f"Modelo Judge fijado: {MODEL_NAME}", flush=True)

    # --- Q4: brief corto ---
    print("\n=== Q4: Judging with a shorter brief ===", flush=True)
    short_judge = image_judge_for(token_factory_model(MODEL_NAME), SHORT_BRIEF)
    q4_details = []
    q4_pass_count = 0
    for name in CASES:
        res = await judge(short_judge, FIXTURES / name)
        out = res.output
        if out.verdict == "PASS":
            q4_pass_count += 1
        print(f"  {name}: {out.verdict} | problems={out.problems}", flush=True)
        q4_details.append(
            {
                "case": name,
                "verdict": out.verdict,
                "problems": out.problems,
                "fix": out.fix,
                "tokens": res.usage.total_tokens,
            }
        )
    print(f"Q4 PASS count: {q4_pass_count}/3", flush=True)

    # --- Q5: consistencia 5x3 = 15 llamadas ---
    print("\n=== Q5: Judge consistency (15 calls) ===", flush=True)
    full_judge = image_judge_for(token_factory_model(MODEL_NAME), FULL_BRIEF)
    matches = 0
    q5_by_case: dict[str, list[str]] = {name: [] for name in CASES}
    for name, expected in CASES.items():
        for run_idx in range(5):
            result = await judge(full_judge, FIXTURES / name)
            verdict = result.output.verdict
            q5_by_case[name].append(verdict)
            if verdict == expected:
                matches += 1
        print(f"  {name} (expected={expected}): {q5_by_case[name]}", flush=True)
    print(f"Q5 matches: {matches}/15", flush=True)

    # --- Q6: loop con Card(max_batches=1) ---
    print("\n=== Q6: Reviews with one batch (Card(max_batches=1)) ===", flush=True)

    async def review_image(ctx: RunContext[Card], image: str) -> Review:
        """
        Check a keyframe option against the brief before making a video from it.
        Pass one of the file names generate_keyframe_options returned.
        Returns PASS, or RETRY with the problems and a fix for the prompt.
        """
        card = ctx.deps
        if image not in card.options():
            raise ModelRetry("Pass one of the file names generate_keyframe_options returned.")
        if image not in card.reviews:
            card.reviews[image] = (await judge(full_judge, FIXTURES / image, usage=ctx.usage)).output
        return card.reviews[image]

    media_instructions = """
You make an animated Christmas card from the brief the user gives you.

1. Write 4 different prompts for the keyframe and generate them with one call
   to generate_keyframe_options.
2. Check every option with review_image.
3. If no option got PASS, call generate_keyframe_options once more, with prompts
   changed by the reviews' fix, and check the new options with review_image.
4. If an option got PASS, call generate_video once, with that keyframe and a prompt
   that says what moves: a slow camera drift, softly falling snow, twinkling lights.
   No people, no faces, no text.
5. Tell the user the clip's name and which keyframe passed. Nobody reviewed the clip
   itself, so don't say the clip is good.
6. If no option got PASS, tell the user why there is no video.
""".strip()

    media_agent = Agent(
        name="media_agent",
        model=lesson_model(),
        deps_type=Card,
        tools=[generate_keyframe_options, review_image, generate_video],
        instructions=media_instructions,
    )

    card = Card(max_batches=1)
    q6_res = await media_agent.run(
        FULL_BRIEF,
        deps=card,
        event_stream_handler=NamedCallback(media_agent),
    )
    print(f"\nQ6 agent output:\n{q6_res.output}", flush=True)
    print(f"Q6 len(card.reviews): {len(card.reviews)}", flush=True)
    print(f"Q6 card.clips: {card.clips}", flush=True)

    summary = {
        "judge_model": MODEL_NAME,
        "q4_pass_count": q4_pass_count,
        "q4_details": q4_details,
        "q5_matches": matches,
        "q5_total": 15,
        "q5_by_case": q5_by_case,
        "q6_reviews_count": len(card.reviews),
        "q6_reviews": {
            k: {"verdict": v.verdict, "problems": v.problems, "fix": v.fix}
            for k, v in card.reviews.items()
        },
        "q6_clips": card.clips,
        "q6_agent_output": q6_res.output,
    }
    out_file = CODE / "hw2_q4_q5_q6_results.json"
    out_file.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nGuardado en: {out_file.name}", flush=True)
    return summary


if __name__ == "__main__":
    asyncio.run(run_all())
