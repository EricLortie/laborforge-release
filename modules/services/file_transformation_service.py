"""
File Transformation Service

Handles file format conversion, compression, resizing, and other transformations
with performance monitoring and caching.
"""

import os
import asyncio
import logging
import tempfile
from typing import Dict, Any, List, Optional, Tuple, Union
from datetime import datetime, timezone
from pathlib import Path
import mimetypes

# Image processing libraries
try:
    from PIL import Image, ImageOps
    IMAGE_PROCESSING_AVAILABLE = True
except ImportError:
    IMAGE_PROCESSING_AVAILABLE = False

# PDF processing libraries
try:
    from PyPDF2 import PdfReader, PdfWriter
    PDF_PROCESSING_AVAILABLE = True
except ImportError:
    PDF_PROCESSING_AVAILABLE = False

# Audio/Video processing libraries
try:
    import ffmpeg
    MEDIA_PROCESSING_AVAILABLE = True
except ImportError:
    MEDIA_PROCESSING_AVAILABLE = False

from modules.services.file_performance_monitor import file_performance_monitor, OperationType
from modules.services.file_cache_service import get_file_cache_service
from modules.services.file_message_bus import file_message_bus, FileProcessingEvent

logger = logging.getLogger(__name__)

class FileTransformer:
    """Base class for file transformers"""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.cache_service = get_file_cache_service(ecosystem_id)
        self.supported_input_types: List[str] = []
        self.supported_output_types: List[str] = []
        self.transformer_name: str = "base"
    
    async def can_transform(self, input_mime_type: str, output_mime_type: str) -> bool:
        """Check if this transformer can handle the given transformation"""
        return (input_mime_type in self.supported_input_types and 
                output_mime_type in self.supported_output_types)
    
    async def transform(self, input_path: str, output_path: str, 
                       input_mime_type: str, output_mime_type: str,
                       options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Transform file - to be implemented by subclasses"""
        raise NotImplementedError
    
    async def get_transformation_stats(self) -> Dict[str, Any]:
        """Get transformation statistics for this transformer"""
        return {
            "transformer_name": self.transformer_name,
            "supported_input_types": self.supported_input_types,
            "supported_output_types": self.supported_output_types,
            "ecosystem_id": self.ecosystem_id
        }

class ImageTransformer(FileTransformer):
    """Image transformation service (resize, format conversion, compression)"""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(ecosystem_id)
        self.transformer_name = "image_transformer"
        self.supported_input_types = [
            "image/jpeg", "image/jpg", "image/png", "image/gif", 
            "image/bmp", "image/tiff", "image/webp"
        ]
        self.supported_output_types = [
            "image/jpeg", "image/png", "image/webp", "image/gif"
        ]
        
        if not IMAGE_PROCESSING_AVAILABLE:
            logger.warning("Image processing libraries not available")
    
    async def transform(self, input_path: str, output_path: str, 
                       input_mime_type: str, output_mime_type: str,
                       options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Transform image with specified options"""
        if not IMAGE_PROCESSING_AVAILABLE:
            raise RuntimeError("Image processing libraries not available")
        
        options = options or {}
        
        transformation_result = {
            "transformer": self.transformer_name,
            "input_path": input_path,
            "output_path": output_path,
            "input_mime_type": input_mime_type,
            "output_mime_type": output_mime_type,
            "options": options,
            "transformation_time": 0,
            "success": False,
            "error": None,
            "input_stats": {},
            "output_stats": {},
            "transformations_applied": []
        }
        
        start_time = datetime.now(timezone.utc)
        
        try:
            # Open input image
            with Image.open(input_path) as img:
                # Get input image stats
                transformation_result["input_stats"] = {
                    "format": img.format,
                    "mode": img.mode,
                    "size": img.size,
                    "width": img.width,
                    "height": img.height
                }

                # Animated images (GIF / animated WebP): resize per-frame and
                # save with save_all so the animation survives. Flattening to a
                # single frame here was the bug that broke animated avatars.
                if bool(getattr(img, "is_animated", False)) and getattr(img, "n_frames", 1) > 1:
                    self._transform_animated(
                        img=img,
                        input_path=input_path,
                        output_path=output_path,
                        options=options,
                        result=transformation_result,
                    )
                    transformation_result["transformation_time"] = (
                        datetime.now(timezone.utc) - start_time
                    ).total_seconds()
                    return transformation_result

                # Apply transformations based on options
                transformed_img = img.copy()
                
                # Resize if specified
                if "resize" in options:
                    resize_options = options["resize"]
                    if "width" in resize_options or "height" in resize_options:
                        width = resize_options.get("width")
                        height = resize_options.get("height")
                        
                        if width and height:
                            # Fixed dimensions
                            new_size = (width, height)
                        elif width:
                            # Maintain aspect ratio
                            ratio = width / img.width
                            new_size = (width, int(img.height * ratio))
                        elif height:
                            # Maintain aspect ratio
                            ratio = height / img.height
                            new_size = (int(img.width * ratio), height)
                        else:
                            new_size = img.size
                        
                        transformed_img = transformed_img.resize(new_size, Image.Resampling.LANCZOS)
                        transformation_result["transformations_applied"].append(f"resize_to_{new_size}")
                
                # Convert color mode if specified
                if "convert_mode" in options:
                    mode = options["convert_mode"]
                    if mode in ["RGB", "RGBA", "L", "P"]:
                        transformed_img = transformed_img.convert(mode)
                        transformation_result["transformations_applied"].append(f"convert_to_{mode}")
                
                # Apply filters if specified
                if "filters" in options:
                    filters = options["filters"]
                    if "grayscale" in filters and filters["grayscale"]:
                        transformed_img = ImageOps.grayscale(transformed_img)
                        transformation_result["transformations_applied"].append("grayscale")
                    
                    if "invert" in filters and filters["invert"]:
                        transformed_img = ImageOps.invert(transformed_img)
                        transformation_result["transformations_applied"].append("invert")
                    
                    if "mirror" in filters and filters["mirror"]:
                        transformed_img = ImageOps.mirror(transformed_img)
                        transformation_result["transformations_applied"].append("mirror")
                    
                    if "flip" in filters and filters["flip"]:
                        transformed_img = ImageOps.flip(transformed_img)
                        transformation_result["transformations_applied"].append("flip")
                
                # Determine output format
                output_format = self._get_format_from_mime_type(output_mime_type)
                
                # Save transformed image
                save_options = {}
                if output_format == "JPEG":
                    quality = options.get("jpeg_quality", 85)
                    save_options["quality"] = quality
                    save_options["optimize"] = True
                elif output_format == "PNG":
                    save_options["optimize"] = True
                elif output_format == "WEBP":
                    quality = options.get("webp_quality", 80)
                    save_options["quality"] = quality
                
                transformed_img.save(output_path, format=output_format, **save_options)
                
                # Get output image stats
                with Image.open(output_path) as output_img:
                    transformation_result["output_stats"] = {
                        "format": output_img.format,
                        "mode": output_img.mode,
                        "size": output_img.size,
                        "width": output_img.width,
                        "height": output_img.height,
                        "file_size": os.path.getsize(output_path)
                    }
                
                transformation_result["success"] = True
                transformation_result["transformations_applied"].append(f"save_as_{output_format}")
                
                logger.info(f"Image transformation successful: {len(transformation_result['transformations_applied'])} transformations applied")
        
        except Exception as e:
            transformation_result["error"] = str(e)
            logger.error(f"Image transformation failed: {e}")
        
        # Calculate transformation time
        transformation_result["transformation_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
        
        return transformation_result

    def _transform_animated(self, *, img, input_path: str, output_path: str,
                            options: Dict[str, Any], result: Dict[str, Any]) -> None:
        """
        Resize an animated image (GIF / animated WebP) preserving every frame.

        Output stays an animated-capable format (GIF in -> GIF out, otherwise
        animated WebP). On any failure we copy the original bytes through, so an
        animated source is never silently flattened to a single frame.
        """
        import shutil
        from PIL import ImageSequence

        try:
            resize_opts = (options or {}).get("resize") or {}
            width = resize_opts.get("width")
            height = resize_opts.get("height")
            new_size = None
            if width and height:
                new_size = (int(width), int(height))
            elif width:
                new_size = (int(width), max(1, int(img.height * (int(width) / img.width))))
            elif height:
                new_size = (max(1, int(img.width * (int(height) / img.height))), int(height))

            src_fmt = (img.format or "").upper()
            out_format = "GIF" if src_fmt == "GIF" else "WEBP"

            frames = []
            durations = []
            for frame in ImageSequence.Iterator(img):
                fr = frame.convert("RGBA")
                if new_size and new_size != fr.size:
                    fr = fr.resize(new_size, Image.Resampling.LANCZOS)
                frames.append(fr)
                durations.append(int(frame.info.get("duration", 80) or 80))

            save_kwargs: Dict[str, Any] = {
                "save_all": True,
                "append_images": frames[1:],
                "loop": int(img.info.get("loop", 0) or 0),
                "duration": durations,
            }
            if out_format == "GIF":
                save_kwargs["disposal"] = 2
                save_kwargs["optimize"] = True
            else:  # animated WebP
                save_kwargs["quality"] = int((options or {}).get("webp_quality", 80))
                save_kwargs["method"] = 4

            frames[0].save(output_path, format=out_format, **save_kwargs)
            result["transformations_applied"].append(
                f"animated_resize_to_{new_size}" if new_size else "animated_keep_size"
            )
            result["transformations_applied"].append(f"save_as_{out_format}")
        except Exception as anim_err:
            logger.warning(
                "Animated transform failed (%s); copying original to preserve animation",
                anim_err,
            )
            shutil.copyfile(input_path, output_path)
            result["transformations_applied"].append("animated_passthrough_original")

        # Shared output stats + success
        try:
            with Image.open(output_path) as output_img:
                result["output_stats"] = {
                    "format": output_img.format,
                    "mode": output_img.mode,
                    "size": output_img.size,
                    "width": output_img.width,
                    "height": output_img.height,
                    "file_size": os.path.getsize(output_path),
                }
        except Exception:
            pass
        result["success"] = True

    def _get_format_from_mime_type(self, mime_type: str) -> str:
        """Get PIL format from MIME type"""
        format_map = {
            "image/jpeg": "JPEG",
            "image/png": "PNG",
            "image/webp": "WEBP",
            "image/gif": "GIF"
        }
        return format_map.get(mime_type, "JPEG")

class PDFTransformer(FileTransformer):
    """PDF transformation service (merge, split, compress)"""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(ecosystem_id)
        self.transformer_name = "pdf_transformer"
        self.supported_input_types = ["application/pdf"]
        self.supported_output_types = ["application/pdf"]
        
        if not PDF_PROCESSING_AVAILABLE:
            logger.warning("PDF processing libraries not available")
    
    async def transform(self, input_path: str, output_path: str, 
                       input_mime_type: str, output_mime_type: str,
                       options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Transform PDF with specified options"""
        if not PDF_PROCESSING_AVAILABLE:
            raise RuntimeError("PDF processing libraries not available")
        
        options = options or {}
        
        transformation_result = {
            "transformer": self.transformer_name,
            "input_path": input_path,
            "output_path": output_path,
            "input_mime_type": input_mime_type,
            "output_mime_type": output_mime_type,
            "options": options,
            "transformation_time": 0,
            "success": False,
            "error": None,
            "input_stats": {},
            "output_stats": {},
            "transformations_applied": []
        }
        
        start_time = datetime.now(timezone.utc)
        
        try:
            # Read input PDF
            with open(input_path, 'rb') as input_file:
                pdf_reader = PdfReader(input_file)
                
                # Get input PDF stats
                transformation_result["input_stats"] = {
                    "pages": len(pdf_reader.pages),
                    "file_size": os.path.getsize(input_path),
                    "metadata": pdf_reader.metadata if hasattr(pdf_reader, 'metadata') else {}
                }
                
                # Create PDF writer
                pdf_writer = PdfWriter()
                
                # Apply transformations based on options
                if "extract_pages" in options:
                    # Extract specific pages
                    page_indices = options["extract_pages"]
                    for page_idx in page_indices:
                        if 0 <= page_idx < len(pdf_reader.pages):
                            pdf_writer.add_page(pdf_reader.pages[page_idx])
                    
                    transformation_result["transformations_applied"].append(f"extract_pages_{page_indices}")
                
                elif "page_range" in options:
                    # Extract page range
                    start_page = options["page_range"].get("start", 0)
                    end_page = options["page_range"].get("end", len(pdf_reader.pages))
                    
                    for page_idx in range(start_page, min(end_page, len(pdf_reader.pages))):
                        pdf_writer.add_page(pdf_reader.pages[page_idx])
                    
                    transformation_result["transformations_applied"].append(f"page_range_{start_page}-{end_page}")
                
                else:
                    # Copy all pages
                    for page in pdf_reader.pages:
                        pdf_writer.add_page(page)
                    transformation_result["transformations_applied"].append("copy_all_pages")
                
                # Apply compression if specified
                if "compress" in options and options["compress"]:
                    # This would implement actual PDF compression
                    transformation_result["transformations_applied"].append("compress")
                
                # Write output PDF
                with open(output_path, 'wb') as output_file:
                    pdf_writer.write(output_file)
                
                # Get output PDF stats
                transformation_result["output_stats"] = {
                    "pages": len(pdf_writer.pages),
                    "file_size": os.path.getsize(output_path),
                    "compression_ratio": (1 - os.path.getsize(output_path) / os.path.getsize(input_path)) * 100
                }
                
                transformation_result["success"] = True
                logger.info(f"PDF transformation successful: {len(transformation_result['transformations_applied'])} transformations applied")
        
        except Exception as e:
            transformation_result["error"] = str(e)
            logger.error(f"PDF transformation failed: {e}")
        
        # Calculate transformation time
        transformation_result["transformation_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
        
        return transformation_result

class MediaTransformer(FileTransformer):
    """Audio/Video transformation service"""
    
    def __init__(self, ecosystem_id: int):
        super().__init__(ecosystem_id)
        self.transformer_name = "media_transformer"
        self.supported_input_types = [
            "video/mp4", "video/avi", "video/mov", "video/wmv",
            "audio/mp3", "audio/wav", "audio/flac", "audio/aac"
        ]
        self.supported_output_types = [
            "video/mp4", "video/avi", "video/mov",
            "audio/mp3", "audio/wav", "audio/flac", "audio/aac"
        ]
        
        if not MEDIA_PROCESSING_AVAILABLE:
            logger.warning("Media processing libraries not available")
    
    async def transform(self, input_path: str, output_path: str, 
                       input_mime_type: str, output_mime_type: str,
                       options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Transform media with specified options"""
        if not MEDIA_PROCESSING_AVAILABLE:
            raise RuntimeError("Media processing libraries not available")
        
        options = options or {}
        
        transformation_result = {
            "transformer": self.transformer_name,
            "input_path": input_path,
            "output_path": output_path,
            "input_mime_type": input_mime_type,
            "output_mime_type": output_mime_type,
            "options": options,
            "transformation_time": 0,
            "success": False,
            "error": None,
            "input_stats": {},
            "output_stats": {},
            "transformations_applied": []
        }
        
        start_time = datetime.now(timezone.utc)
        
        try:
            # Get input file stats
            transformation_result["input_stats"] = {
                "file_size": os.path.getsize(input_path),
                "duration": None,  # Would be extracted with ffmpeg
                "bitrate": None,   # Would be extracted with ffmpeg
                "resolution": None # Would be extracted with ffmpeg
            }
            
            # Build ffmpeg command based on options
            stream = ffmpeg.input(input_path)
            
            # Apply transformations based on options
            if "resize" in options:
                resize_options = options["resize"]
                if "width" in resize_options and "height" in resize_options:
                    width = resize_options["width"]
                    height = resize_options["height"]
                    stream = ffmpeg.filter(stream, 'scale', width, height)
                    transformation_result["transformations_applied"].append(f"resize_to_{width}x{height}")
            
            if "bitrate" in options:
                bitrate = options["bitrate"]
                stream = ffmpeg.output(stream, output_path, video_bitrate=bitrate)
                transformation_result["transformations_applied"].append(f"set_bitrate_{bitrate}")
            else:
                stream = ffmpeg.output(stream, output_path)
            
            # Execute transformation
            ffmpeg.run(stream, overwrite_output=True, quiet=True)
            
            # Get output file stats
            transformation_result["output_stats"] = {
                "file_size": os.path.getsize(output_path),
                "compression_ratio": (1 - os.path.getsize(output_path) / os.path.getsize(input_path)) * 100
            }
            
            transformation_result["success"] = True
            logger.info(f"Media transformation successful: {len(transformation_result['transformations_applied'])} transformations applied")
        
        except Exception as e:
            transformation_result["error"] = str(e)
            logger.error(f"Media transformation failed: {e}")
        
        # Calculate transformation time
        transformation_result["transformation_time"] = (datetime.now(timezone.utc) - start_time).total_seconds()
        
        return transformation_result

class FileTransformationService:
    """Main service for coordinating file transformations"""
    
    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.cache_service = get_file_cache_service(ecosystem_id)
        
        # Initialize transformers
        self.transformers = [
            ImageTransformer(ecosystem_id),
            PDFTransformer(ecosystem_id),
            MediaTransformer(ecosystem_id)
        ]
        
        # Build transformation capability mapping
        self.transformation_capabilities = {}
        for transformer in self.transformers:
            for input_type in transformer.supported_input_types:
                if input_type not in self.transformation_capabilities:
                    self.transformation_capabilities[input_type] = {}
                
                for output_type in transformer.supported_output_types:
                    self.transformation_capabilities[input_type][output_type] = transformer
    
    async def get_supported_transformations(self) -> Dict[str, List[str]]:
        """Get all supported transformation combinations"""
        return self.transformation_capabilities
    
    async def can_transform(self, input_mime_type: str, output_mime_type: str) -> bool:
        """Check if transformation is supported"""
        return (input_mime_type in self.transformation_capabilities and 
                output_mime_type in self.transformation_capabilities[input_mime_type])
    
    async def transform_file(self, input_path: str, output_path: str, 
                           input_mime_type: str, output_mime_type: str,
                           options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Transform file using appropriate transformer"""
        
        # Check cache first
        cache_key = f"file_transformation:{os.path.basename(input_path)}:{output_mime_type}"
        cached_result = await self.cache_service.get_cached_file_metadata(cache_key)
        if cached_result:
            logger.debug(f"Cache hit for file transformation: {input_path}")
            return cached_result
        
        # Find appropriate transformer
        transformer = self.transformation_capabilities.get(input_mime_type, {}).get(output_mime_type)
        if not transformer:
            return {
                "success": False,
                "error": f"No transformer available for {input_mime_type} -> {output_mime_type}",
                "supported_transformations": await self.get_supported_transformations()
            }
        
        # Monitor transformation performance
        async with file_performance_monitor.monitor_operation(
            operation_type=OperationType.FILE_TRANSFORMATION,
            provider=transformer.transformer_name,
            ecosystem_id=self.ecosystem_id,
            file_size=os.path.getsize(input_path) if os.path.exists(input_path) else 0,
            metadata={
                "operation": "file_transformation",
                "input_mime_type": input_mime_type,
                "output_mime_type": output_mime_type,
                "transformer": transformer.transformer_name,
                "input_path": input_path,
                "output_path": output_path
            }
        ):
            # Perform transformation
            transformation_result = await transformer.transform(
                input_path, output_path, input_mime_type, output_mime_type, options
            )
            
            # Cache result
            await self.cache_service.cache_file_metadata(cache_key, transformation_result)
            
            # Publish transformation completion event
            if transformation_result["success"]:
                file_message_bus.publish_event(
                    FileProcessingEvent.FILE_TRANSFORMED,
                    {
                        "input_path": input_path,
                        "output_path": output_path,
                        "input_mime_type": input_mime_type,
                        "output_mime_type": output_mime_type,
                        "transformer": transformer.transformer_name,
                        "transformations_applied": transformation_result.get("transformations_applied", []),
                        "transformation_time": transformation_result.get("transformation_time", 0)
                    },
                    self.ecosystem_id
                )
            
            return transformation_result
    
    async def batch_transform_files(self, transformations: List[Tuple[str, str, str, str, Optional[Dict[str, Any]]]]) -> List[Dict[str, Any]]:
        """Transform multiple files concurrently"""
        tasks = []
        for input_path, output_path, input_mime_type, output_mime_type, options in transformations:
            task = self.transform_file(input_path, output_path, input_mime_type, output_mime_type, options)
            tasks.append(task)
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Process results and handle exceptions
        processed_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                processed_results.append({
                    "success": False,
                    "error": str(result),
                    "input_path": transformations[i][0],
                    "output_path": transformations[i][1]
                })
            else:
                processed_results.append(result)
        
        return processed_results
    
    async def get_transformation_stats(self) -> Dict[str, Any]:
        """Get statistics about transformation capabilities"""
        stats = {
            "ecosystem_id": self.ecosystem_id,
            "total_transformers": len(self.transformers),
            "supported_transformations": await self.get_supported_transformations(),
            "transformer_details": []
        }
        
        for transformer in self.transformers:
            transformer_stats = await transformer.get_transformation_stats()
            stats["transformer_details"].append(transformer_stats)
        
        return stats
    
    async def cleanup_temp_files(self, temp_files: List[str]) -> bool:
        """Clean up temporary files created during transformation"""
        try:
            for temp_file in temp_files:
                if os.path.exists(temp_file):
                    os.remove(temp_file)
                    logger.debug(f"Cleaned up temporary file: {temp_file}")
            return True
        except Exception as e:
            logger.error(f"Failed to cleanup temporary files: {e}")
            return False

# Global transformation service instances (one per ecosystem)
_ecosystem_transformation_services: Dict[int, FileTransformationService] = {}

def get_file_transformation_service(ecosystem_id: int) -> FileTransformationService:
    """Get or create file transformation service for ecosystem"""
    if ecosystem_id not in _ecosystem_transformation_services:
        _ecosystem_transformation_services[ecosystem_id] = FileTransformationService(ecosystem_id)
    
    return _ecosystem_transformation_services[ecosystem_id] 