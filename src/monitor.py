import threading
import queue
import logging
import cv2
import time
import asyncio
from datetime import datetime
from collections import deque
from .detector import VideoAnomalyDetector
from .alert import AlertSystem

logger = logging.getLogger(__name__)

class CampusSafetyMonitor:
    """Main monitoring system that orchestrates detection and alerts"""
    def __init__(self, camera_sources):
        self.camera_sources = camera_sources if isinstance(camera_sources, list) else [camera_sources]
        self.detector = VideoAnomalyDetector()
        self.alert_system = AlertSystem()
        self.monitoring = False
        self.frame_queues = {i: queue.Queue(maxsize=32) for i in range(len(self.camera_sources))}
    async def start_monitoring(self):
        self.monitoring = True
        logger.info(f"Starting monitoring on {len(self.camera_sources)} camera(s)")
        capture_threads = []
        for i, source in enumerate(self.camera_sources):
            thread = threading.Thread(
                target=self.capture_frames, 
                args=(source, i),
                daemon=True
            )
            thread.start()
            capture_threads.append(thread)
        await self.processing_loop()
    def capture_frames(self, source, camera_id):
        cap = cv2.VideoCapture(source)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 30)
        frame_buffer = deque(maxlen=16)
        while self.monitoring:
            ret, frame = cap.read()
            if not ret:
                logger.warning(f"Failed to read frame from camera {camera_id}")
                continue
            frame_buffer.append(frame.copy())
            if len(frame_buffer) == 16:
                try:
                    self.frame_queues[camera_id].put_nowait({
                        'frames': list(frame_buffer),
                        'timestamp': datetime.now(),
                        'camera_id': camera_id,
                        'latest_frame': frame.copy()
                    })
                except queue.Full:
                    try:
                        self.frame_queues[camera_id].get_nowait()
                        self.frame_queues[camera_id].put_nowait({
                            'frames': list(frame_buffer),
                            'timestamp': datetime.now(),
                            'camera_id': camera_id,
                            'latest_frame': frame.copy()
                        })
                    except queue.Empty:
                        pass
        cap.release()
    async def processing_loop(self):
        while self.monitoring:
            for camera_id, frame_queue in self.frame_queues.items():
                if not frame_queue.empty():
                    try:
                        frame_data = frame_queue.get_nowait()
                        await self.process_frame_set(frame_data)
                    except queue.Empty:
                        continue
            await asyncio.sleep(0.1)
    async def process_frame_set(self, frame_data):
        frames = frame_data['frames']
        timestamp = frame_data['timestamp']
        camera_id = frame_data['camera_id']
        latest_frame = frame_data['latest_frame']
        is_anomaly, predicted_class, confidence_scores = self.detector.detect_anomaly(frames)
        if is_anomaly:
            alert_data = {
                'alert_id': f"alert_{int(time.time())}_{camera_id}",
                'timestamp': timestamp.isoformat(),
                'camera_id': camera_id,
                'detected_class': predicted_class,
                'confidence': confidence_scores['final_confidence'],
                'location': f"Camera {camera_id}",
                'severity': self.get_severity_level(predicted_class),
                'message': f"ALERT: {predicted_class} detected on Camera {camera_id} with {confidence_scores['final_confidence']:.2f} confidence",
                'details': confidence_scores
            }
            await self.alert_system.send_alert(alert_data, latest_frame)
            logger.warning(f"ANOMALY DETECTED: {predicted_class} on Camera {camera_id} "
                         f"(Confidence: {confidence_scores['final_confidence']:.2f})")
    def get_severity_level(self, detected_class):
        high_severity = ['Explosion', 'Shooting', 'Assault', 'Arson', 'Fighting']
        medium_severity = ['Burglary', 'Robbery', 'Stealing', 'Vandalism']
        if detected_class in high_severity:
            return 'HIGH'
        elif detected_class in medium_severity:
            return 'MEDIUM'
        else:
            return 'LOW'

    def create_alert(self, alert_type: str, description: str, camera_id: int, severity: str, location: str = None):
        """Create and return an alert object"""
        import time
        
        alert_data = {
            'id': f"alert_{int(time.time())}_{camera_id}",
            'alert_type': alert_type,
            'description': description,
            'camera_id': camera_id,
            'severity': severity.upper(),
            'location': location or f"Camera {camera_id}",
            'timestamp': datetime.now().isoformat(),
            'status': 'active'
        }
        
        # Log the alert creation
        logger.warning(f"ALERT CREATED: {alert_type} on Camera {camera_id} "
                      f"(Severity: {severity}) - {description}")
        
        # Store alert (you might want to add this to a database or persistent storage)
        if not hasattr(self, 'alerts'):
            self.alerts = []
        self.alerts.append(alert_data)
        
        # Return an alert object with id attribute for compatibility
        class Alert:
            def __init__(self, alert_data):
                self.id = alert_data['id']
                self.alert_type = alert_data['alert_type']
                self.description = alert_data['description']
                self.camera_id = alert_data['camera_id']
                self.severity = alert_data['severity']
                self.location = alert_data['location']
                self.timestamp = alert_data['timestamp']
                self.status = alert_data['status']
                
        return Alert(alert_data)

    def get_alerts(self):
        """Get all alerts"""
        return getattr(self, 'alerts', [])

    def stop_monitoring(self):
        self.monitoring = False
        logger.info("Monitoring stopped")
