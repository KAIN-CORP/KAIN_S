"""VISUALS stage: one generated asset per scene + a license ledger.

Shorts use the video-generation provider (motion-friendly, vertical), longs use
the image provider (chapter stills, horizontal). Every asset's license and
source are recorded so the Tester and a human can audit provenance later.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from pathlib import Path

from shared.providers.base import ImageProvider, VideoGenProvider
from shared.schemas.common import VideoFormat

from app.pipeline.async_utils import run_async
from app.pipeline.models import AssetLicense, ScriptPlan, VisualLedger

logger = logging.getLogger("creator.pipeline.visuals")


def generate_visuals(
    script: ScriptPlan,
    video_provider: VideoGenProvider,
    image_provider: ImageProvider,
    out_dir: Path,
) -> VisualLedger:
    """Generate one asset per scene and record its provenance."""
    out_dir.mkdir(parents=True, exist_ok=True)
    entries: list[AssetLicense] = []
    total = Decimal("0")

    for scene in script.scenes:
        if script.format is VideoFormat.SHORT:
            out_path = out_dir / f"scene_{scene.index:03d}.mp4"
            asset = run_async(
                video_provider.generate_video(
                    scene.visual_prompt,
                    duration_seconds=scene.duration_seconds,
                    aspect_ratio=script.aspect_ratio,
                    out_path=str(out_path),
                )
            )
            kind = "video"
            provider = video_provider
        else:
            out_path = out_dir / f"scene_{scene.index:03d}.png"
            asset = run_async(
                image_provider.generate_image(
                    scene.visual_prompt,
                    size="1920x1080",
                    out_path=str(out_path),
                )
            )
            kind = "image"
            provider = image_provider

        total += asset.cost
        entries.append(
            AssetLicense(
                scene_index=scene.index,
                kind=kind,
                path=asset.path,
                mime_type=asset.mime_type,
                license=asset.license,
                provider=getattr(provider, "name", "unknown"),
                source_url=asset.source_url,
                cost=str(asset.cost),
            )
        )
        logger.info(
            "visual_scene_generated",
            extra={
                "scene": scene.index,
                "kind": kind,
                "provider": getattr(provider, "name", "unknown"),
                "license": asset.license,
            },
        )

    return VisualLedger(entries=entries, total_cost=str(total))
