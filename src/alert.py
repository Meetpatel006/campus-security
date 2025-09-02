import logging
from datetime import datetime
from pathlib import Path
import cv2
import asyncio

logger = logging.getLogger(__name__)

class AlertSystem:
    """Handles real-time alerts via multiple channels"""
    def __init__(self, push_service_config=None):
        self.push_service_config = push_service_config or {}
    async def send_alert(self, alert_data, frame_snapshot=None):
        tasks = []
        if self.push_service_config:
            tasks.append(self.send_push_notification(alert_data))
        if frame_snapshot is not None:
            tasks.append(self.save_snapshot(frame_snapshot, alert_data))
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
    async def send_push_notification(self, alert_data):
        try:
            logger.info(f"Push notification would be sent: {alert_data['message']}")
        except Exception as e:
            logger.error(f"Failed to send push notification: {e}")
    async def save_snapshot(self, frame, alert_data):
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"alert_snapshot_{timestamp}.jpg"
            filepath = Path("snapshots") / filename
            filepath.parent.mkdir(exist_ok=True)
            cv2.imwrite(str(filepath), frame)
            logger.info(f"Snapshot saved: {filepath}")
        except Exception as e:
            logger.error(f"Failed to save snapshot: {e}")
