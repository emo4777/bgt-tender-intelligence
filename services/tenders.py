from __future__ import annotations

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from models.tender import Tender


def tenders_dataframe(session: Session) -> pd.DataFrame:
    tenders = session.scalars(select(Tender)).all()
    columns = [
        "id", "title", "buyer", "country", "publication_date", "deadline",
        "estimated_value", "currency", "cpv_code", "description",
        "official_source_url",
        "score", "score_explanation",
    ]
    return pd.DataFrame(
        [{column: getattr(tender, column) for column in columns} for tender in tenders],
        columns=columns,
    )
