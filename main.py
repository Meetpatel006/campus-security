
import logging
import asyncio
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
from src.monitor import CampusSafetyMonitor

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Initialize FastAPI app
app = FastAPI(
    title="Campus Safety API",
    description="Campus Safety Monitoring System with integrated API",
    version="1.0.0"
)

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize monitoring system
CAMERA_SOURCES = [
    0,  # Default webcam
    # 'rtsp://camera1_ip:port/stream',
    # 'rtsp://camera2_ip:port/stream',
]
monitor = CampusSafetyMonitor(camera_sources=CAMERA_SOURCES)

# Pydantic models
class Camera(BaseModel):
    id: int
    source: str
    status: str
    name: Optional[str] = None

class CameraCreate(BaseModel):
    source: str
    name: Optional[str] = None

class Alert(BaseModel):
    id: int
    type: str
    description: str
    camera_id: int
    timestamp: datetime
    severity: str
    status: str
    location: Optional[str] = None

class AlertCreate(BaseModel):
    type: str
    description: str
    camera_id: int
    severity: str
    location: Optional[str] = None

class MonitoringStatus(BaseModel):
    status: str
    active_cameras: int
    alerts_count: int
    system_health: str

# Camera endpoints
@app.get("/api/cameras", response_model=List[Camera])
async def get_cameras():
    """Get all registered cameras"""
    try:
        cameras = monitor.get_cameras()
        return [Camera(
            id=idx,
            source=str(cam),
            status="active" if monitor.is_camera_active(idx) else "inactive",
            name=f"Camera {idx}"
        ) for idx, cam in enumerate(cameras)]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/cameras", response_model=Camera)
async def add_camera(camera: CameraCreate):
    """Add a new camera to the monitoring system"""
    try:
        camera_id = monitor.add_camera(camera.source)
        return Camera(
            id=camera_id,
            source=camera.source,
            status="inactive",
            name=camera.name
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# Alert endpoints
@app.get("/api/alerts", response_model=List[Alert])
async def get_alerts():
    """Get all alerts"""
    try:
        return monitor.get_alerts()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/alerts", response_model=Alert)
async def create_alert(alert: AlertCreate):
    """Create a new alert"""
    try:
        new_alert = monitor.create_alert(
            alert_type=alert.type,
            description=alert.description,
            camera_id=alert.camera_id,
            severity=alert.severity,
            location=alert.location
        )
        return new_alert
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# Monitoring endpoints
@app.get("/api/monitoring/status", response_model=MonitoringStatus)
async def get_monitoring_status():
    """Get current monitoring system status"""
    try:
        return MonitoringStatus(
            status="running" if monitor.is_running() else "stopped",
            active_cameras=monitor.get_active_camera_count(),
            alerts_count=monitor.get_alert_count(),
            system_health=monitor.get_system_health()
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/monitoring/start")
async def start_monitoring():
    """Start the monitoring system"""
    try:
        await monitor.start_monitoring()
        return {"message": "Monitoring system started successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/monitoring/stop")
async def stop_monitoring():
    """Stop the monitoring system"""
    try:
        monitor.stop_monitoring()
        return {"message": "Monitoring system stopped successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "message": "Welcome to Campus Safety Monitoring System API",
        "version": "1.0.0",
        "status": "running" if monitor.is_running() else "stopped"
    }

# Run the FastAPI application with uvicorn
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")