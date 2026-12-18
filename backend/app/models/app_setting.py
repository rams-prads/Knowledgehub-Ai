from datetime import datetime

from sqlalchemy import JSON, Column, DateTime, String

from app.database.database import Base


class AppSetting(Base):
    """One setting an administrator changed on the Settings page.

    Only changed settings are stored; everything else keeps the value from
    the server's environment (see app.services.settings_service).
    """

    __tablename__ = "app_settings"

    key = Column(String(80), primary_key=True)

    value = Column(JSON, nullable=False)

    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    updated_by = Column(String(80), nullable=True)
