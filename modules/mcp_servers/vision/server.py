"""
Vision MCP Server - Image Analysis Implementation

Provides tools for analyzing images using vision-capable LLMs:
- analyze_image: Answer questions about images
- extract_text_from_image: OCR text extraction
- describe_image: Generate natural language descriptions
- analyze_document: Extract structured data from document images
- analyze_chart: Extract data from charts and graphs

Uses UnifiedModelResolver with capability="vision_analysis" for model selection.
"""

import base64
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


def _is_base64_image(data: str) -> bool:
    """Check if string appears to be base64-encoded image data."""
    if not data:
        return False
    # Check for data URI format
    if data.startswith("data:image/"):
        return True
    # Check if it looks like raw base64 (no whitespace, valid chars)
    if len(data) > 100 and not any(c in data for c in [" ", "\n", "http"]):
        try:
            # Try to decode a small sample
            base64.b64decode(data[:100] + "==")
            return True
        except Exception:
            pass
    return False


def _prepare_image_content(image_url: Optional[str], image_base64: Optional[str]) -> Optional[Dict[str, Any]]:
    """
    Prepare image content block for LiteLLM multimodal message.

    Returns dict with format: {"type": "image_url", "image_url": {"url": "..."}}
    """
    if image_base64:
        # Handle raw base64 or data URI
        if image_base64.startswith("data:image/"):
            url = image_base64
        else:
            # Assume PNG if no MIME type provided
            url = f"data:image/png;base64,{image_base64}"
        return {"type": "image_url", "image_url": {"url": url}}

    if image_url:
        # Handle data URI passed as URL
        if image_url.startswith("data:image/"):
            return {"type": "image_url", "image_url": {"url": image_url}}
        # Regular URL
        if image_url.startswith(("http://", "https://", "/")):
            return {"type": "image_url", "image_url": {"url": image_url}}

    return None


async def _call_vision_model(
    *,
    ecosystem_id: int,
    prompt: str,
    image_content: Dict[str, Any],
    max_tokens: int = 2000,
) -> Dict[str, Any]:
    """
    Call a vision-capable LLM with multimodal content.

    Returns dict with:
    - success: bool
    - content: str (the model's response)
    - model: str (the model used)
    - error: str (if success=False)
    """
    from modules.providers.unified_model_resolver import UnifiedModelResolver, ModelResolutionScope
    from modules.services.model_name_parser import ModelNameParser
    from modules.providers.litellm_unified import LiteLLMUnifiedProvider

    try:
        # Resolve vision model
        resolver = UnifiedModelResolver()
        scope = ModelResolutionScope(ecosystem_id=ecosystem_id, capability="vision_analysis")
        call_spec = resolver.resolve_model(scope)

        if not call_spec or not call_spec.litellm_model:
            return {
                "success": False,
                "error": "No vision model configured. Configure vision_analysis in ecosystem settings.",
                "content": None,
                "model": None,
            }

        litellm_model = call_spec.litellm_model
        provider_name, _model_name = ModelNameParser.parse_provider_model(litellm_model)

        # Build multimodal message
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    image_content,
                ]
            }
        ]

        provider = LiteLLMUnifiedProvider(
            provider=provider_name,
            ecosystem_id=ecosystem_id,
            runtime_call_spec=call_spec,
        )
        from modules.providers.litellm_cost_callback import call_context
        with call_context(ecosystem_id=ecosystem_id):
            response = await provider.acompletion(
                messages=messages,
                max_tokens=max_tokens,
                operation="vision_analysis",
                request_metadata={"prompt_length": len(prompt)},
            )

        # Extract response content
        content = None
        if hasattr(response, "choices") and response.choices:
            message = response.choices[0].message
            content = getattr(message, "content", None)

        if not content:
            return {
                "success": False,
                "error": "No content in model response",
                "content": None,
                "model": litellm_model,
            }

        return {
            "success": True,
            "content": content,
            "model": litellm_model,
            "error": None,
        }

    except Exception as e:
        logger.exception(f"Vision model call failed: {e}")
        return {
            "success": False,
            "error": str(e),
            "content": None,
            "model": None,
        }


class VisionServer(BaseMCPServer):
    """
    Vision MCP Server implementation.

    Provides image analysis tools using vision-capable LLMs like GPT-4o,
    Claude 3.5 Sonnet, or Gemini Pro Vision.
    """

    SERVER_NAME = "vision-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Image analysis using vision-capable LLMs"

    @mcp_tool(
        name="analyze_image",
        title="Analyze Image",
        description="Analyze an image and answer a specific question about it. "
                    "Provide either image_url (public URL) or image_base64 (base64-encoded data).",
        one_of_groups=[["image_url", "image_base64"]],
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "answer": {"type": "string", "description": "The model's answer to the question"},
                "question": {"type": "string"},
                "model": {"type": "string"},
                "analyzed_at": {"type": "string", "format": "date-time"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _analyze_image(
        self,
        question: str,
        image_url: Optional[str] = None,
        image_base64: Optional[str] = None,
        detail_level: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Answer a specific question about an image."""
        if not ecosystem_id:
            return {
                "status": "error",
                "error": "ecosystem_id is required",
                "display_type": "tool_output",
            }

        # Validate inputs
        if not question or not question.strip():
            return {
                "status": "error",
                "error": "question is required",
                "display_type": "tool_output",
            }

        image_content = _prepare_image_content(image_url, image_base64)
        if not image_content:
            return {
                "status": "error",
                "error": "Either image_url or image_base64 is required",
                "display_type": "tool_output",
            }

        # Build prompt
        detail_instruction = ""
        if detail_level == "high":
            detail_instruction = "Provide a thorough, detailed analysis. "
        elif detail_level == "low":
            detail_instruction = "Keep your answer concise and focused. "

        prompt = f"{detail_instruction}Question about this image: {question.strip()}"

        # Call vision model
        result = await _call_vision_model(
            ecosystem_id=ecosystem_id,
            prompt=prompt,
            image_content=image_content,
            max_tokens=2000,
        )

        if not result["success"]:
            return {
                "status": "error",
                "error": result["error"],
                "display_type": "tool_output",
            }

        return {
            "status": "success",
            "answer": result["content"],
            "question": question,
            "model": result["model"],
            "analyzed_at": datetime.now(timezone.utc).isoformat(),
            "display_type": "tool_output",
        }

    @mcp_tool(
        name="extract_text_from_image",
        title="Extract Text from Image",
        description="Extract text from an image using OCR. Works well with documents, "
                    "screenshots, signs, and any image containing text.",
        one_of_groups=[["image_url", "image_base64"]],
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "extracted_text": {"type": "string"},
                "character_count": {"type": "integer"},
                "preserve_layout": {"type": "boolean"},
                "model": {"type": "string"},
                "extracted_at": {"type": "string", "format": "date-time"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _extract_text_from_image(
        self,
        image_url: Optional[str] = None,
        image_base64: Optional[str] = None,
        preserve_layout: Optional[bool] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Extract text from an image (OCR)."""
        if not ecosystem_id:
            return {
                "status": "error",
                "error": "ecosystem_id is required",
                "display_type": "tool_output",
            }

        image_content = _prepare_image_content(image_url, image_base64)
        if not image_content:
            return {
                "status": "error",
                "error": "Either image_url or image_base64 is required",
                "display_type": "tool_output",
            }

        # Build OCR prompt
        if preserve_layout:
            prompt = (
                "Extract ALL text visible in this image. "
                "Preserve the original layout and formatting as much as possible. "
                "Use line breaks and spacing to represent the visual structure. "
                "If there are columns, tables, or sections, maintain their organization. "
                "Output only the extracted text, no commentary."
            )
        else:
            prompt = (
                "Extract ALL text visible in this image. "
                "Return the text as continuous prose, reading in natural order "
                "(typically left-to-right, top-to-bottom). "
                "Output only the extracted text, no commentary."
            )

        # Call vision model
        result = await _call_vision_model(
            ecosystem_id=ecosystem_id,
            prompt=prompt,
            image_content=image_content,
            max_tokens=4000,  # Higher limit for document text
        )

        if not result["success"]:
            return {
                "status": "error",
                "error": result["error"],
                "display_type": "tool_output",
            }

        extracted_text = result["content"].strip()

        return {
            "status": "success",
            "extracted_text": extracted_text,
            "character_count": len(extracted_text),
            "preserve_layout": preserve_layout or False,
            "model": result["model"],
            "extracted_at": datetime.now(timezone.utc).isoformat(),
            "display_type": "tool_output",
        }

    @mcp_tool(
        name="describe_image",
        title="Describe Image",
        description="Generate a natural language description of an image. "
                    "Useful for accessibility (alt text), content understanding, or creative writing.",
        one_of_groups=[["image_url", "image_base64"]],
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "description": {"type": "string"},
                "style": {"type": "string"},
                "model": {"type": "string"},
                "described_at": {"type": "string", "format": "date-time"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _describe_image(
        self,
        image_url: Optional[str] = None,
        image_base64: Optional[str] = None,
        style: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Generate a description of an image."""
        if not ecosystem_id:
            return {
                "status": "error",
                "error": "ecosystem_id is required",
                "display_type": "tool_output",
            }

        image_content = _prepare_image_content(image_url, image_base64)
        if not image_content:
            return {
                "status": "error",
                "error": "Either image_url or image_base64 is required",
                "display_type": "tool_output",
            }

        # Build description prompt based on style
        style = (style or "detailed").lower()

        if style == "brief":
            prompt = (
                "Describe this image in one concise sentence. "
                "Focus on the main subject and key visual elements."
            )
            max_tokens = 200
        elif style == "accessibility":
            prompt = (
                "Write an accessibility description (alt text) for this image. "
                "Be descriptive enough for someone who cannot see the image to understand it. "
                "Include: main subject, important visual details, colors, text visible, "
                "and any actions or emotions depicted. Keep it informative but concise."
            )
            max_tokens = 500
        elif style == "creative":
            prompt = (
                "Describe this image in a vivid, evocative way suitable for creative writing. "
                "Paint a picture with words, capturing the mood, atmosphere, and details "
                "that make this image unique."
            )
            max_tokens = 800
        elif style == "technical":
            prompt = (
                "Provide a technical description of this image. "
                "Include: composition, apparent resolution/quality, color palette, "
                "lighting conditions, perspective, and any identifiable technical attributes."
            )
            max_tokens = 600
        else:  # detailed (default)
            prompt = (
                "Describe this image in detail. Include:\n"
                "1. Main subject and what is happening\n"
                "2. Setting and background\n"
                "3. Colors, lighting, and mood\n"
                "4. Any text or notable details\n"
                "5. Overall impression"
            )
            max_tokens = 1000

        # Call vision model
        result = await _call_vision_model(
            ecosystem_id=ecosystem_id,
            prompt=prompt,
            image_content=image_content,
            max_tokens=max_tokens,
        )

        if not result["success"]:
            return {
                "status": "error",
                "error": result["error"],
                "display_type": "tool_output",
            }

        return {
            "status": "success",
            "description": result["content"],
            "style": style,
            "model": result["model"],
            "described_at": datetime.now(timezone.utc).isoformat(),
            "display_type": "tool_output",
        }

    @mcp_tool(
        name="analyze_document",
        title="Analyze Document",
        description="Analyze a document image and extract structured information. "
                    "Works with invoices, receipts, forms, ID cards, business cards, etc.",
        one_of_groups=[["image_url", "image_base64"]],
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "document_type": {"type": "string"},
                "extracted_data": {"type": "string"},
                "model": {"type": "string"},
                "analyzed_at": {"type": "string", "format": "date-time"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _analyze_document(
        self,
        image_url: Optional[str] = None,
        image_base64: Optional[str] = None,
        document_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Extract structured data from a document image."""
        if not ecosystem_id:
            return {
                "status": "error",
                "error": "ecosystem_id is required",
                "display_type": "tool_output",
            }

        image_content = _prepare_image_content(image_url, image_base64)
        if not image_content:
            return {
                "status": "error",
                "error": "Either image_url or image_base64 is required",
                "display_type": "tool_output",
            }

        # Build document analysis prompt based on type
        doc_type = (document_type or "general").lower()

        if doc_type == "invoice":
            prompt = (
                "Analyze this invoice image and extract the following information:\n"
                "- Vendor/Company name\n"
                "- Invoice number\n"
                "- Invoice date\n"
                "- Due date (if shown)\n"
                "- Line items (description, quantity, unit price, total)\n"
                "- Subtotal, tax, and total amount\n"
                "- Payment terms or instructions\n\n"
                "Format the output as structured data. Include any additional relevant details."
            )
        elif doc_type == "receipt":
            prompt = (
                "Analyze this receipt image and extract:\n"
                "- Store/Merchant name\n"
                "- Date and time of transaction\n"
                "- Items purchased (name, quantity, price)\n"
                "- Subtotal, tax, total\n"
                "- Payment method used\n"
                "- Receipt/transaction number\n\n"
                "Format as structured data."
            )
        elif doc_type == "form":
            prompt = (
                "Analyze this form image and extract all filled-in information:\n"
                "- Identify each field/label and its corresponding value\n"
                "- Note any checkboxes and whether they are checked\n"
                "- Include signatures if present (note as '[signature present]')\n"
                "- Note any handwritten vs. typed text\n\n"
                "Present as field-value pairs."
            )
        elif doc_type == "id_card":
            prompt = (
                "Analyze this ID card/document image and extract:\n"
                "- Type of document (passport, driver's license, etc.)\n"
                "- Name\n"
                "- Date of birth\n"
                "- Document number\n"
                "- Expiration date\n"
                "- Issuing authority/country\n"
                "- Any other visible fields\n\n"
                "Note: Do not include the actual ID number in full if visible - use partial masking (e.g., XXX-XX-1234)."
            )
        elif doc_type == "business_card":
            prompt = (
                "Analyze this business card and extract:\n"
                "- Name and title\n"
                "- Company/Organization\n"
                "- Phone number(s)\n"
                "- Email address\n"
                "- Website\n"
                "- Physical address\n"
                "- Social media handles\n\n"
                "Format as structured contact information."
            )
        else:  # general
            prompt = (
                "Analyze this document image and extract all relevant information.\n"
                "1. First, identify the type of document\n"
                "2. Extract all text and data in a structured format\n"
                "3. Note any important dates, numbers, or reference codes\n"
                "4. Identify any signatures, stamps, or official marks\n"
                "5. Summarize the document's purpose\n\n"
                "Present the information in a clear, organized format."
            )

        # Call vision model
        result = await _call_vision_model(
            ecosystem_id=ecosystem_id,
            prompt=prompt,
            image_content=image_content,
            max_tokens=3000,
        )

        if not result["success"]:
            return {
                "status": "error",
                "error": result["error"],
                "display_type": "tool_output",
            }

        return {
            "status": "success",
            "document_type": doc_type,
            "extracted_data": result["content"],
            "model": result["model"],
            "analyzed_at": datetime.now(timezone.utc).isoformat(),
            "display_type": "tool_output",
        }

    @mcp_tool(
        name="analyze_chart",
        title="Analyze Chart",
        description="Analyze a chart, graph, or data visualization and extract the data. "
                    "Works with bar charts, line graphs, pie charts, tables, etc.",
        one_of_groups=[["image_url", "image_base64"]],
        read_only=True,
        estimated_duration=DurationEstimate.MODERATE,
        output_schema={
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["success", "error"]},
                "chart_type": {"type": "string"},
                "extracted_data": {"type": "string"},
                "model": {"type": "string"},
                "analyzed_at": {"type": "string", "format": "date-time"},
                "error": {"type": "string"},
            },
            "required": ["status"],
        },
    )
    async def _analyze_chart(
        self,
        image_url: Optional[str] = None,
        image_base64: Optional[str] = None,
        chart_type: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Extract data from a chart or graph image."""
        if not ecosystem_id:
            return {
                "status": "error",
                "error": "ecosystem_id is required",
                "display_type": "tool_output",
            }

        image_content = _prepare_image_content(image_url, image_base64)
        if not image_content:
            return {
                "status": "error",
                "error": "Either image_url or image_base64 is required",
                "display_type": "tool_output",
            }

        # Build chart analysis prompt
        c_type = (chart_type or "auto").lower()

        if c_type == "bar":
            prompt = (
                "Analyze this bar chart and extract:\n"
                "1. Chart title and axis labels\n"
                "2. Each bar's category/label and its value\n"
                "3. Units of measurement\n"
                "4. Any notable patterns or comparisons\n\n"
                "Present the data in a tabular format (category | value) "
                "and include a brief summary of what the chart shows."
            )
        elif c_type == "line":
            prompt = (
                "Analyze this line chart/graph and extract:\n"
                "1. Chart title and axis labels\n"
                "2. Data points for each line (X value, Y value)\n"
                "3. Line labels/legends if multiple lines\n"
                "4. Trends (increasing, decreasing, stable)\n"
                "5. Notable peaks, valleys, or inflection points\n\n"
                "Present the data series and summarize the key trends."
            )
        elif c_type == "pie":
            prompt = (
                "Analyze this pie chart and extract:\n"
                "1. Chart title\n"
                "2. Each segment's label and percentage/value\n"
                "3. The largest and smallest segments\n"
                "4. Total if shown\n\n"
                "List all segments with their values and provide a brief interpretation."
            )
        elif c_type == "table":
            prompt = (
                "Analyze this table/data grid and extract:\n"
                "1. Table title if present\n"
                "2. Column headers\n"
                "3. Row data (all rows, preserving structure)\n"
                "4. Any totals, averages, or summary rows\n\n"
                "Reproduce the table in markdown format with proper alignment."
            )
        elif c_type == "scatter":
            prompt = (
                "Analyze this scatter plot and extract:\n"
                "1. Chart title and axis labels\n"
                "2. Approximate data point positions\n"
                "3. Any visible correlation (positive, negative, none)\n"
                "4. Outliers or clusters\n"
                "5. Trend line if present\n\n"
                "Describe the distribution and any patterns visible."
            )
        else:  # auto-detect
            prompt = (
                "Analyze this chart/graph/data visualization:\n\n"
                "1. First, identify the type of chart (bar, line, pie, scatter, table, etc.)\n"
                "2. Extract the title, labels, and legend\n"
                "3. Extract all data values you can read from the visualization\n"
                "4. Identify the units of measurement\n"
                "5. Note any trends, patterns, or notable findings\n\n"
                "Present the extracted data in an appropriate format (table, list, etc.) "
                "and provide a summary of what the visualization communicates."
            )

        # Call vision model
        result = await _call_vision_model(
            ecosystem_id=ecosystem_id,
            prompt=prompt,
            image_content=image_content,
            max_tokens=3000,
        )

        if not result["success"]:
            return {
                "status": "error",
                "error": result["error"],
                "display_type": "tool_output",
            }

        return {
            "status": "success",
            "chart_type": c_type if c_type != "auto" else "detected",
            "extracted_data": result["content"],
            "model": result["model"],
            "analyzed_at": datetime.now(timezone.utc).isoformat(),
            "display_type": "tool_output",
        }

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Vision MCP Server."""
        return {
            "status": "healthy",
            "service": self.SERVER_NAME,
            "version": self.SERVER_VERSION,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tools_count": len(self._tool_definitions),
            "capabilities": [
                "image_analysis",
                "ocr",
                "image_description",
                "document_analysis",
                "chart_extraction",
            ],
        }
