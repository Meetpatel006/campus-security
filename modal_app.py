import modal
import os
import logging
import sys
import uuid
import time
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta, timezone
import base64
import io

# Simple rate limiter to prevent queue buildup
class SimpleRateLimiter:
    def __init__(self, max_requests_per_second=2):
        self.max_requests_per_second = max_requests_per_second
        self.requests = []
    
    def is_allowed(self):
        now = time.time()
        # Remove requests older than 1 second
        self.requests = [req_time for req_time in self.requests if now - req_time < 1.0]
        
        if len(self.requests) < self.max_requests_per_second:
            self.requests.append(now)
            return True
        return False

# Global rate limiter
rate_limiter = SimpleRateLimiter(max_requests_per_second=3)


# Persistent volume (Modal v1.x API) — mount it at /data (not /app)
volume = modal.Volume.from_name("campus-safety-volume", create_if_missing=True)

# Add local source into the image so /app/src contains your code
image = (
    modal.Image.debian_slim()
    .apt_install(
        "libgl1-mesa-glx",
        "libglib2.0-0",
        "libsm6",
        "libxext6",
        "libxrender-dev",
        "libgomp1",
        "libgtk-3-0",
        "git",
        "wget",
        "curl",
        "ffmpeg",
        "libavcodec-extra",
        "python3-opencv"
    )
    .pip_install(
        "fastapi[standard]",
        "pydantic",
        "torch",
        "torchvision", 
        "torchaudio",
        "transformers>=4.35.0",
        "numpy<2",  # Downgrade NumPy to 1.x for OpenCV compatibility
        "opencv-python-headless==4.8.1.78",  # Specify version for compatibility
        "aiohttp",
        "requests",
        "Pillow",
        "azure-storage-blob",
        "python-multipart",
        "accelerate",  # For faster model loading
    )
    .run_commands("python3 -c 'import cv2; print(cv2.__version__)'")  # Verify OpenCV installation
    .add_local_dir("./src", "/app/src")
)

# Initialize Modal app
app = modal.App("campus-safety")

# Global variable for the safety system
safety_system = None
container_initialized = False

# Azure Blob Storage configuration
AZURE_CONTAINER_NAME = "campus-safety-videos"

def get_azure_blob_client():
    """Initialize Azure Blob Storage client"""
    try:
        from azure.storage.blob import BlobServiceClient
        
        account_name = os.getenv("AZURE_STORAGE_ACCOUNT_NAME")
        account_key = os.getenv("AZURE_STORAGE_KEY")
        blob_endpoint = os.getenv("AZURE_BLOB_ENDPOINT")
        
        # Validate configuration
        if not account_name or not account_key:
            raise ValueError("Azure storage account name and key must be provided")
        
        blob_service_client = BlobServiceClient(
            account_url=blob_endpoint,
            credential=account_key
        )
        
        # Test the connection with a simple operation
        try:
            # Try to get account information to verify connection
            account_info = blob_service_client.get_account_information()
            logging.info(f"Azure Blob Storage client initialized successfully. Account type: {account_info.get('account_kind', 'Unknown')}")
        except Exception as test_error:
            logging.warning(f"Azure Blob Storage connection test failed, but proceeding: {test_error}")
            # Don't raise here as the connection might still work for our operations
        
        return blob_service_client
        
    except Exception as e:
        logging.error(f"Failed to initialize Azure Blob Storage client: {e}")
        raise



async def ensure_container_exists(blob_client):
    """Ensure the Azure container exists, create if it doesn't"""
    try:
        container_client = blob_client.get_container_client(AZURE_CONTAINER_NAME)
        # Try to get container properties
        container_client.get_container_properties()
        logging.info(f"Container '{AZURE_CONTAINER_NAME}' already exists")
    except Exception as e:
        logging.warning(f"Container '{AZURE_CONTAINER_NAME}' not found: {e}")
        try:
            # Create container with public read access for blobs
            container_client = blob_client.get_container_client(AZURE_CONTAINER_NAME)
            container_client.create_container(public_access='blob')
            logging.info(f"Created container '{AZURE_CONTAINER_NAME}' with public blob access")
        except Exception as create_error:
            logging.error(f"Failed to create container '{AZURE_CONTAINER_NAME}': {create_error}")
            raise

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

class VideoFrame(BaseModel):
    camera_id: int
    frame_data: str  # base64 encoded image
    timestamp: datetime

class DetectionResult(BaseModel):
    camera_id: int
    is_anomaly: bool
    detected_class: str
    confidence: float
    timestamp: datetime
    details: dict

class VideoUpload(BaseModel):
    video_url: str  # Azure blob URL or base64 encoded video
    camera_id: Optional[int] = 1
    location: Optional[str] = None

class VideoProcessingResult(BaseModel):
    video_id: str
    camera_id: int
    is_anomaly: bool
    detected_class: str
    confidence: float
    timestamp: datetime
    alerts_generated: List[dict]
    video_url: str
    location: Optional[str] = None

class VideoUploadRequest(BaseModel):
    video_data: str  # base64 encoded video
    camera_id: Optional[int] = 1
    location: Optional[str] = None


# Plain class (no @app.cls). Lazy-import monitor inside.
class CampusSafetySystem:
    def __init__(self, camera_sources: Optional[str] = None):
        self.camera_sources = camera_sources or os.getenv("CAMERA_SOURCES", "0")
        self.monitor: Optional[object] = None
        self.is_monitoring: bool = False

    def _parse_camera_sources(self) -> List[int]:
        raw = (self.camera_sources or "").strip()
        if not raw:
            return [0]
        try:
            return [int(s) for s in raw.split(",") if s.strip()]
        except Exception:
            return [0]

    def _ensure_monitor(self):
        if self.monitor is None:
            # Add /app to path for module imports
            if "/app" not in sys.path:
                sys.path.insert(0, "/app")
            from src.monitor import CampusSafetyMonitor  # noqa: E402
            parsed_sources = self._parse_camera_sources()
            logging.info(f"Creating CampusSafetyMonitor with sources: {parsed_sources}")
            self.monitor = CampusSafetyMonitor(camera_sources=parsed_sources)
            logging.info("CampusSafetyMonitor created successfully")

    def start(self):
        self._ensure_monitor()
        if not self.is_monitoring:
            self.monitor.start_monitoring()
            self.is_monitoring = True

    def stop(self):
        if self.is_monitoring:
            self.monitor.stop_monitoring()
            self.is_monitoring = False

    def get_cameras(self):
        self._ensure_monitor()
        return self.monitor.get_cameras()

    def add_camera(self, source: str):
        self._ensure_monitor()
        return self.monitor.add_camera(source)

    def get_alerts(self):
        self._ensure_monitor()
        return self.monitor.get_alerts()

    def create_alert(self, alert_type: str, description: str, camera_id: int, severity: str, location: Optional[str] = None):
        self._ensure_monitor()
        return self.monitor.create_alert(
            alert_type=alert_type,
            description=description,
            camera_id=camera_id,
            severity=severity,
            location=location,
        )

    def detect_anomaly_from_video(self, video_path: str, camera_id: int, location: Optional[str] = None):
        """Process a video file for anomaly detection"""
        import cv2
        import time
        self._ensure_monitor()
        try:
            logging.info(f"Starting video analysis for: {video_path}")
            
            # Open video file
            cap = cv2.VideoCapture(video_path)
            if not cap.isOpened():
                raise Exception(f"Could not open video file: {video_path}")
            
            # Get video properties
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            fps = cap.get(cv2.CAP_PROP_FPS)
            duration = total_frames / fps if fps > 0 else 0
            
            logging.info(f"Video properties - Total frames: {total_frames}, FPS: {fps:.2f}, Duration: {duration:.2f}s")
            
            frames = []
            frame_count = 0
            alerts_generated = []
            last_log_time = time.time()
            analysis_start_time = time.time()
            
            # Limit processing to avoid timeouts (max 5 minutes of processing)
            max_processing_time = 300  # 5 minutes
            max_frames_to_process = min(total_frames, 1000)  # Limit to 1000 frames max
            
            # Read frames from video
            while frame_count < max_frames_to_process:
                ret, frame = cap.read()
                if not ret:
                    logging.info(f"End of video reached at frame {frame_count}")
                    break
                
                frames.append(frame)
                frame_count += 1
                
                # Log progress every 100 frames
                if frame_count % 100 == 0:
                    elapsed = time.time() - analysis_start_time
                    logging.info(f"Processed {frame_count}/{max_frames_to_process} frames in {elapsed:.2f}s")
                    
                    # Check for timeout
                    if elapsed > max_processing_time:
                        logging.warning(f"Video processing timeout after {elapsed:.2f}s, stopping analysis")
                        break
                
                # Process every 16 frames (for performance and model requirements)
                if len(frames) >= 16:
                    try:
                        logging.info(f"Running anomaly detection on frames {frame_count-15} to {frame_count}")
                        
                        # Run detection on these frames with timeout handling
                        detection_start = time.time()
                        is_anomaly, detected_class, details = self.monitor.detector.detect_anomaly(frames)
                        detection_time = time.time() - detection_start
                        
                        logging.info(f"Detection completed in {detection_time:.2f}s - Anomaly: {is_anomaly}, Class: {detected_class}")
                        
                        # Create alert if anomaly detected
                        if is_anomaly and detected_class != 'Normal Videos':
                            try:
                                alert = self.create_alert(
                                    alert_type=detected_class,
                                    description=f"Video anomaly detected: {detected_class}",
                                    camera_id=camera_id,
                                    severity="high" if details.get('final_confidence', 0) > 0.8 else "medium",
                                    location=location
                                )
                                alerts_generated.append({
                                    'alert_id': alert.id if hasattr(alert, 'id') else len(alerts_generated),
                                    'type': detected_class,
                                    'confidence': details.get('final_confidence', 0),
                                    'frame_number': frame_count,
                                    'timestamp': datetime.now().isoformat()
                                })
                                logging.info(f"Alert created for {detected_class} with confidence {details.get('final_confidence', 0)}")
                            except Exception as alert_error:
                                logging.error(f"Error creating alert: {alert_error}")
                        
                        # Keep only the last 8 frames and add 8 new ones for overlapping analysis
                        frames = frames[-8:]
                        
                    except Exception as detection_error:
                        logging.error(f"Error in anomaly detection: {detection_error}")
                        # Continue processing even if one detection fails
                        frames = frames[-8:]  # Keep some frames for next iteration
            
            cap.release()
            total_processing_time = time.time() - analysis_start_time
            logging.info(f"Video analysis completed in {total_processing_time:.2f}s. Processed {frame_count} frames, generated {len(alerts_generated)} alerts")
            
            # Final analysis result
            if alerts_generated:
                # Return the highest confidence detection
                best_alert = max(alerts_generated, key=lambda x: x['confidence'])
                logging.info(f"Best detection: {best_alert['type']} with confidence {best_alert['confidence']}")
                return {
                    'is_anomaly': True,
                    'detected_class': best_alert['type'],
                    'confidence': best_alert['confidence'],
                    'alerts_generated': alerts_generated,
                    'total_frames': frame_count,
                    'processing_time': total_processing_time
                }
            else:
                logging.info("No anomalies detected in video")
                return {
                    'is_anomaly': False,
                    'detected_class': 'Normal Videos',
                    'confidence': 0.0,
                    'alerts_generated': [],
                    'total_frames': frame_count,
                    'processing_time': total_processing_time
                }
            
        except Exception as e:
            logging.error(f"Error in video detection: {e}")
            return {
                'is_anomaly': False,
                'detected_class': 'Error',
                'confidence': 0.0,
                'alerts_generated': [],
                'error': str(e),
                'total_frames': frame_count if 'frame_count' in locals() else 0
            }
        finally:
            # Ensure video capture is always released
            if 'cap' in locals():
                cap.release()

    async def download_and_process_video(self, video_url: str, camera_id: int, location: Optional[str] = None):
        """Download video from Azure blob and process it"""
        try:
            import requests
            from azure.storage.blob import generate_blob_sas, BlobSasPermissions
            
            # Create a temporary file for the video
            video_id = str(uuid.uuid4())
            temp_video_path = f"/tmp/{video_id}.mp4"
            
            logging.info(f"Downloading video from: {video_url}")
            
            # Download video from Azure blob with proper headers and timeout
            headers = {
                'User-Agent': 'Campus-Safety-API/1.0'
            }
            
            response = requests.get(video_url, stream=True, headers=headers, timeout=300)
            response.raise_for_status()
            
            # Check if we got actual video content
            content_type = response.headers.get('content-type', '')
            if not content_type.startswith('video/'):
                logging.warning(f"Unexpected content type: {content_type}")
            
            # Save video to temporary file
            total_size = 0
            with open(temp_video_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
                        total_size += len(chunk)
            
            logging.info(f"Downloaded video to {temp_video_path}, size: {total_size} bytes")
            
            # Verify the file was downloaded correctly
            if not os.path.exists(temp_video_path) or os.path.getsize(temp_video_path) == 0:
                raise Exception(f"Downloaded file is empty or doesn't exist: {temp_video_path}")
            
            # Process the video
            result = self.detect_anomaly_from_video(temp_video_path, camera_id, location)
            
            # Clean up temporary file
            try:
                if os.path.exists(temp_video_path):
                    os.remove(temp_video_path)
                    logging.info(f"Cleaned up temporary file: {temp_video_path}")
            except Exception as cleanup_error:
                logging.warning(f"Failed to clean up temporary file: {cleanup_error}")
                
            return {
                'video_id': video_id,
                'video_url': video_url,
                'download_size': total_size,
                **result
            }
            
        except Exception as e:
            logging.error(f"Error downloading and processing video: {e}")
            raise Exception(f"Video processing failed: {str(e)}")

    
    def detect_anomaly_from_frame(self, frame_data: str, camera_id: int):
        """Process a single frame for anomaly detection"""
        from PIL import Image
        import numpy as np
        self._ensure_monitor()
        try:
            # Decode base64 image
            image_data = base64.b64decode(frame_data.split(',')[1])  # Remove data:image/jpeg;base64,
            image = Image.open(io.BytesIO(image_data))
            
            # Convert to RGB if not already (PIL might load as RGBA or other formats)
            if image.mode != 'RGB':
                image = image.convert('RGB')
            
            frame = np.array(image)
            
            # Ensure frame is in correct format (OpenCV uses BGR but we want RGB)
            if len(frame.shape) == 3 and frame.shape[2] == 3:
                # Process single frame immediately for real-time response
                if hasattr(self.monitor, 'detector'):
                    # Add frame to buffer for context (keep last 4 frames for temporal analysis)
                    self.monitor.detector.frame_buffer.append(frame)
                    
                    buffer_size = len(self.monitor.detector.frame_buffer)
                    
                    # Process immediately with available frames (minimum 1 frame)
                    frames = list(self.monitor.detector.frame_buffer)
                    logging.info(f"Processing {len(frames)} frame(s) for real-time detection")
                    
                    is_anomaly, detected_class, details = self.monitor.detector.detect_anomaly(frames)
                    
                    logging.info(f"Detection result: anomaly={is_anomaly}, class={detected_class}, confidence={details.get('final_confidence', 0)}")
                    
                    # Create alert if anomaly detected
                    if is_anomaly:
                        self.create_alert(
                            alert_type=detected_class,
                            description=f"Anomaly detected: {detected_class}",
                            camera_id=camera_id,
                            severity="high" if details.get('final_confidence', 0) > 0.8 else "medium"
                        )
                    
                    return {
                        'is_anomaly': bool(is_anomaly),
                        'detected_class': detected_class,
                        'confidence': float(details.get('final_confidence', 0)),
                        'details': details
                    }
            
            return {
                'is_anomaly': False,
                'detected_class': 'Invalid Frame',
                'confidence': 0.0,
                'details': {'error': 'Invalid frame format'}
            }
            
        except Exception as e:
            logging.error(f"Error in frame detection: {e}")
            return {
                'is_anomaly': False,
                'detected_class': 'Error',
                'confidence': 0.0,
                'details': {'error': str(e)}
            }

    def get_status(self):
        self._ensure_monitor()
        return {
            "status": "running" if self.is_monitoring else "stopped",
            "active_cameras": self.monitor.get_active_camera_count(),
            "alerts_count": self.monitor.get_alert_count(),
            "system_health": self.monitor.get_system_health(),
        }

@app.function(
    image=image, 
    volumes={"/data": volume},
    gpu="T4",  # Use NVIDIA T4 GPU for faster inference
    memory=8192,  # Increased memory for GPU processing
    timeout=300,  # Reduced timeout for better responsiveness
    max_containers=3,  # Updated parameter name (was concurrency_limit)
    scaledown_window=60,  # Updated parameter name (was container_idle_timeout) - shorter for cost efficiency
    secrets=[modal.Secret.from_name("campus-safety-secrets")],  # Use Modal secrets
)
@modal.asgi_app()
def fastapi_app():
    """Create and configure FastAPI application"""
    
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        global safety_system, container_initialized
        
        # Check if already initialized in this container
        if container_initialized and safety_system is not None:
            logging.info("Campus Safety System already initialized in this container")
            yield
            return
            
        logging.basicConfig(level=logging.INFO)
        logger = logging.getLogger(__name__)
        
        logger.info("Initializing Campus Safety System...")
        try:
            # Initialize Azure Blob Storage
            blob_client = get_azure_blob_client()
            await ensure_container_exists(blob_client)
            
            # Initialize the safety system
            safety_system = CampusSafetySystem()
            container_initialized = True
            logger.info("Campus Safety System initialized successfully")
        except Exception as e:
            logger.error(f"Failed to initialize system: {e}")
            raise

        yield

        logger.info("Shutting down Campus Safety System")
        if safety_system and safety_system.is_monitoring:
            safety_system.stop()

    # Create FastAPI app
    web_app = FastAPI(
        title="Campus Safety API",
        description="Campus Safety Monitoring System with integrated API",
        version="1.0.0",
        lifespan=lifespan
    )

    web_app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,  # Set to False when using allow_origins=["*"]
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=["*"],
    )

    # API routes
    @web_app.get("/api/cameras", response_model=List[Camera])
    async def get_cameras():
        try:
            cameras = safety_system.get_cameras()
            return [Camera(id=idx, source=str(cam), status="active", name=f"Camera {idx}") for idx, cam in enumerate(cameras)]
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @web_app.post("/api/cameras", response_model=Camera)
    async def add_camera(camera: CameraCreate):
        try:
            camera_id = safety_system.add_camera(camera.source)
            return Camera(id=camera_id, source=camera.source, status="inactive", name=camera.name)
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @web_app.get("/api/alerts", response_model=List[Alert])
    async def get_alerts():
        try:
            return safety_system.get_alerts()
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @web_app.post("/api/alerts", response_model=Alert)
    async def create_alert(alert: AlertCreate):
        try:
            new_alert = safety_system.create_alert(
                alert_type=alert.type,
                description=alert.description,
                camera_id=alert.camera_id,
                severity=alert.severity,
                location=alert.location,
            )
            return new_alert
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @web_app.get("/api/monitoring/status", response_model=MonitoringStatus)
    async def get_monitoring_status():
        try:
            status = safety_system.get_status()
            return MonitoringStatus(**status)
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @web_app.post("/api/monitoring/start")
    async def start_monitoring():
        try:
            safety_system.start()
            return {"message": "Monitoring system started successfully"}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @web_app.post("/api/monitoring/stop")
    async def stop_monitoring():
        try:
            safety_system.stop()
            return {"message": "Monitoring system stopped successfully"}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @web_app.post("/api/detect/frame", response_model=DetectionResult)
    async def detect_frame(frame: VideoFrame):
        # Check rate limit to prevent queue buildup
        if not rate_limiter.is_allowed():
            raise HTTPException(status_code=429, detail="Rate limit exceeded. Too many requests.")
            
        try:
            result = safety_system.detect_anomaly_from_frame(frame.frame_data, frame.camera_id)
            return DetectionResult(
                camera_id=frame.camera_id,
                is_anomaly=result['is_anomaly'],
                detected_class=result['detected_class'],
                confidence=result['confidence'],
                timestamp=datetime.now(),
                details=result['details']
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @web_app.options("/api/detect/video")
    async def options_detect_video():
        """Handle CORS preflight for video detection endpoint"""
        return {"message": "OK"}

    @web_app.post("/api/detect/video", response_model=VideoProcessingResult)
    async def process_video(video_request: VideoUpload, background_tasks: BackgroundTasks):
        """Process a video from Azure blob storage for anomaly detection"""
        try:
            # Process the video
            result = await safety_system.download_and_process_video(
                video_url=video_request.video_url,
                camera_id=video_request.camera_id or 1,
                location=video_request.location
            )
            
            return VideoProcessingResult(
                video_id=result['video_id'],
                camera_id=video_request.camera_id or 1,
                is_anomaly=result['is_anomaly'],
                detected_class=result['detected_class'],
                confidence=result['confidence'],
                timestamp=datetime.now(),
                alerts_generated=result.get('alerts_generated', []),
                video_url=video_request.video_url,
                location=video_request.location
            )
        except Exception as e:
            logging.error(f"Error in video processing: {e}")
            raise HTTPException(status_code=500, detail=f"Video processing failed: {str(e)}")

    @web_app.options("/api/upload/video")
    async def options_upload_video():
        """Handle CORS preflight for video upload endpoint"""
        return {"message": "OK"}

    @web_app.post("/api/upload/video")
    async def upload_video_to_azure(
        request: VideoUploadRequest,
        background_tasks: BackgroundTasks
    ):
        """Upload video to Azure blob storage and return URL for processing"""
        try:
            # Extract parameters from request
            video_data = request.video_data
            camera_id = request.camera_id
            location = request.location
            
            from azure.storage.blob import generate_blob_sas, BlobSasPermissions, ContentSettings
            
            # Decode base64 video
            if video_data.startswith('data:video/'):
                video_data = video_data.split(',')[1]
            
            video_bytes = base64.b64decode(video_data)
            
            # Generate unique filename
            video_id = str(uuid.uuid4())
            blob_name = f"videos/{video_id}.mp4"  # Add folder structure
            
            # Get Azure blob client and ensure container exists
            blob_client = get_azure_blob_client()
            await ensure_container_exists(blob_client)
            
            # Upload to Azure
            blob_client_instance = blob_client.get_blob_client(
                container=AZURE_CONTAINER_NAME,
                blob=blob_name
            )
            
            # Upload with proper content type using ContentSettings object
            content_settings = ContentSettings(content_type='video/mp4')
            blob_client_instance.upload_blob(
                video_bytes, 
                overwrite=True,
                content_settings=content_settings
            )
            
            logging.info(f"Successfully uploaded blob: {blob_name}")
            
            # Generate SAS URL for access
            account_name = os.getenv("AZURE_STORAGE_ACCOUNT_NAME")
            account_key = os.getenv("AZURE_STORAGE_KEY")
            blob_endpoint = os.getenv("AZURE_BLOB_ENDPOINT")
            
            # Generate SAS token with proper permissions
            sas_token = generate_blob_sas(
                account_name=account_name,
                container_name=AZURE_CONTAINER_NAME,
                blob_name=blob_name,
                account_key=account_key,
                permission=BlobSasPermissions(read=True),
                expiry=datetime.now(timezone.utc) + timedelta(hours=24)  # 24 hour access
            )
            
            # Construct the full URL
            video_url = f"{blob_endpoint.rstrip('/')}/{AZURE_CONTAINER_NAME}/{blob_name}?{sas_token}"
            
            # Verify the blob exists by trying to get its properties
            try:
                blob_properties = blob_client_instance.get_blob_properties()
                logging.info(f"Blob verification successful. Size: {blob_properties.size} bytes")
            except Exception as verify_error:
                logging.error(f"Blob verification failed: {verify_error}")
                raise HTTPException(status_code=500, detail=f"Blob upload verification failed: {str(verify_error)}")
            
            return {
                "video_id": video_id,
                "video_url": video_url,
                "blob_name": blob_name,
                "container_name": AZURE_CONTAINER_NAME,
                "blob_size": blob_properties.size,
                "message": "Video uploaded successfully to Azure Blob Storage"
            }
            
        except Exception as e:
            logging.error(f"Error uploading video to Azure: {e}")
            raise HTTPException(status_code=500, detail=f"Video upload failed: {str(e)}")

    @web_app.options("/api/process/video-complete")
    async def options_process_video_complete():
        """Handle CORS preflight for video processing endpoint"""
        return {"message": "OK"}

    @web_app.post("/api/process/video-complete", response_model=VideoProcessingResult)
    async def upload_and_process_video(
        request: VideoUploadRequest,
        background_tasks: BackgroundTasks
    ):
        """Complete workflow: Upload video to Azure and process it for anomaly detection"""
        try:
            # Extract parameters from request
            video_data = request.video_data
            camera_id = request.camera_id
            location = request.location
            
            # Step 1: Upload video to Azure
            upload_result = await upload_video_to_azure(
                request=request,
                background_tasks=background_tasks
            )
            
            # Step 2: Process the uploaded video
            video_request = VideoUpload(
                video_url=upload_result["video_url"],
                camera_id=camera_id,
                location=location
            )
            
            result = await process_video(video_request, background_tasks)
            
            # Add upload info to result
            result_dict = result.model_dump()
            result_dict['upload_info'] = {
                'blob_name': upload_result['blob_name'],
                'video_id': upload_result['video_id']
            }
            
            return VideoProcessingResult(**result_dict)
            
        except Exception as e:
            logging.error(f"Error in complete video processing: {e}")
            raise HTTPException(status_code=500, detail=f"Complete video processing failed: {str(e)}")

    @web_app.get("/")
    async def root():
        try:
            status = safety_system.get_status()
            return {"message": "Welcome to Campus Safety Monitoring System API", "version": "1.0.0", "status": status["status"]}
        except Exception as e:
            return {"message": "Welcome to Campus Safety Monitoring System API", "version": "1.0.0", "status": "initializing"}

    return web_app

# CLI commands for deployment
@app.local_entrypoint()
def main():
    """Deploy the application"""
    print("Deploying Campus Safety API to Modal...")
    print("FastAPI app deployed and ready to serve requests.")

# Test endpoint
@app.local_entrypoint()
def test():
    """Test the deployed API"""
    import requests
    import time
    
    # Get the deployed URL
    url = fastapi_app.web_url
    print(f"Testing API at: {url}")
    
    # Test health endpoint
    print("Testing root endpoint...")
    try:
        response = requests.get(f"{url}/")
        print(f"Root endpoint: {response.status_code} - {response.json()}")
    except Exception as e:
        print(f"Root endpoint test failed: {e}")
    
    # Test monitoring status endpoint
    print("Testing monitoring status endpoint...")
    try:
        response = requests.get(f"{url}/api/monitoring/status")
        print(f"Monitoring status: {response.status_code} - {response.json()}")
    except Exception as e:
        print(f"Monitoring status test failed: {e}")
    
    # Test cameras endpoint
    print("Testing cameras endpoint...")
    try:
        response = requests.get(f"{url}/api/cameras")
        print(f"Cameras: {response.status_code} - {response.json()}")
    except Exception as e:
        print(f"Cameras test failed: {e}")
    
    # Test video upload endpoint
    print("Testing video upload endpoint...")
    try:
        # This is just a test to see if the endpoint responds properly
        test_video_data = "data:video/mp4;base64,dGVzdA=="  # Just "test" in base64
        response = requests.post(
            f"{url}/api/upload/video",
            json={
                "video_data": test_video_data,
                "camera_id": 1,
                "location": "Test Location"
            }
        )
        print(f"Video upload test: {response.status_code}")
        if response.status_code != 200:
            print(f"Response: {response.text}")
    except Exception as e:
        print(f"Video upload test failed: {e}")

@app.local_entrypoint()
def test_video_processing():
    """Test video processing workflow"""
    import requests
    
    url = fastapi_app.web_url
    print(f"Testing video processing workflow at: {url}")
    
    # Create a simple test video data (this would be a real video in practice)
    test_video_data = "data:video/mp4;base64,dGVzdCB2aWRlbyBkYXRh"  # Just test data
    
    try:
        print("Testing complete video processing workflow...")
        response = requests.post(
            f"{url}/api/process/video-complete",
            json={
                "video_data": test_video_data,
                "camera_id": 1,
                "location": "Test Campus Location"
            },
            timeout=300  # 5 minute timeout for video processing
        )
        
        print(f"Video processing: {response.status_code}")
        if response.status_code == 200:
            result = response.json()
            print(f"Processing result: {result}")
        else:
            print(f"Error response: {response.text}")
            
    except Exception as e:
        print(f"Video processing test failed: {e}")

if __name__ == "__main__":
    main()
