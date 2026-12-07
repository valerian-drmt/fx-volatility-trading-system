"""``regime_snapshot_history.p_calm / p_stressed / p_pre_event`` leave.

They held the probabilities of a 3-component Gaussian mixture that ran in
shadow beside the threshold rule (``detect_regime``) since migration 010.
The mixture was never promoted: trained on a calm-only window its three
components did not correspond to calm / stressed / pre-event, and no order,
signal or screen read the columns. The fit (analytics engine), the inference
(vol engine) and the routes that showed the columns are removed with them.
The label, the features and the event dampener stay.

The table comment loses its mention of the probabilities.

The downgrade puts the three columns back, empty: the old values meant
nothing.

Revision ID: 080_drop_regime_gmm_probas
Revises: 079_drop_disconnect_counter
Create Date: 2026-12-07
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "080_drop_regime_gmm_probas"
down_revision: str | None = "079_drop_disconnect_counter"
branch_labels: str | None = None
depends_on: str | None = None

_TABLE = "regime_snapshot_history"
_COLUMNS = ("p_calm", "p_stressed", "p_pre_event")
_COMMENT_OLD = (
    "One row per vol-engine cycle — regime label, the features that drove "
    "the classification, GMM probas, event_dampener. Append-only."
)
_COMMENT_NEW = (
    "One row per vol-engine cycle — regime label, the features that drove "
    "the classification, event_dampener. Append-only."
)


def upgrade() -> None:
    for name in _COLUMNS:
        op.drop_column(_TABLE, name)
    op.create_table_comment(_TABLE, _COMMENT_NEW, existing_comment=_COMMENT_OLD)


def downgrade() -> None:
    op.create_table_comment(_TABLE, _COMMENT_OLD, existing_comment=_COMMENT_NEW)
    for name in _COLUMNS:
        op.add_column(_TABLE, sa.Column(name, sa.Numeric(6, 4)))
