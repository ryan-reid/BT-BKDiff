"""Compatibility re-export shim; canonical logic lives in ``d2lib.domain.skill_damage``."""

from d2lib.domain.skill_damage import ELEMENTS, LINEAR_PARAMETERS, skill_damage_preview

__all__ = ["ELEMENTS", "LINEAR_PARAMETERS", "skill_damage_preview"]
