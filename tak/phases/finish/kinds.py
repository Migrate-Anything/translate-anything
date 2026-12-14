"""The kinds of unit of the end of a run: the files that are not code (the surveyor's plan, the manifest's change,
whose check builds the target, a group's rewrite and its review) and the delivery (its check builds a clean copy)."""

from __future__ import annotations

from tak.phases.common.record import NO_DOCS, Check, Kind, is_, of
from tak.phases.finish import matcheck
from tak.phases.finish.brief_deliver import _deliver
from tak.phases.finish.brief_materials import (
    _manifest,
    _review_group,
    _rewrite,
    _survey,
    _unknown,
)
from tak.run import delivercontract
from tak.source import materials
from tak.testing import deliver

SLOW = True
_FILES = Check("materials", lambda ws, ph, u: matcheck.verify_unit(ws, u))
SURVEY = Kind("materials.plan", "materials", is_(materials.PLAN), _survey, _FILES, (("doc", "materials-surveyor"),))
MANIFEST = Kind("materials.manifest", "materials", is_(materials.MANIFEST), _manifest,
                Check("materials", lambda ws, ph, u: matcheck.verify_unit(ws, u), SLOW),
                (("doc", "materials-writer"),))
REWRITE = Kind("materials.rewrite", "materials", of(materials.REWRITE, materials.FIX), _rewrite, _FILES,
               (("doc", "materials-writer"),))
REVIEW = Kind("materials.review", "materials", of(materials.REVIEW, materials.REVIEW2), _review_group, _FILES,
              (("doc", "materials-reviewer"),))
OTHER = Kind("materials", "materials", None, _unknown, _FILES)
MATERIALS = (SURVEY, MANIFEST, REWRITE, REVIEW, OTHER)
DELIVER = Kind("deliver", "deliver", None, _deliver,
               Check("deliver", lambda ws, ph, u: deliver.check.verify(ws), SLOW,
                     args=lambda ws, i, x: ("deliver", delivercontract.UID)),
               (("deliver", "deliverer"),), NO_DOCS)

KINDS = (*MATERIALS, DELIVER)
