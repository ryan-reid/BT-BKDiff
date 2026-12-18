"""Compatibility re-export shim; canonical logic lives in ``d2lib.domain.skill_procs``."""

from d2lib.domain.skill_procs import (
    _effective_missile_src_damage,
    classify_skill_procs,
)

__all__ = ["_effective_missile_src_damage", "classify_skill_procs"]
