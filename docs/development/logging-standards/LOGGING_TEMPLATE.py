#!/usr/bin/env python3
"""
LaborForge Logging Template

This template provides a complete example of proper logging implementation
for all types of functions in the LaborForge system.

Copy and adapt this template for your functions.
"""

from datetime import datetime
from modules.logging_utils import get_logger, performance_logger, EventCategory, ErrorSeverity

# Template for a typical service function
def example_service_function(param1: str, param2: int, ecosystem_id: int = 1):
    """
    Example service function with comprehensive logging.

    Args:
        param1: Description of param1
        param2: Description of param2
        ecosystem_id: Ecosystem identifier

    Returns:
        Dict with operation results
    """

    # ✅ STEP 1: Initialize logger with tenant context
    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # ✅ STEP 2: Log function entry with all parameters
    logger.info("🔵 Function entry: example_service_function", {
        "ecosystem_id": ecosystem_id,
        "param1": param1,
        "param2": param2,
        "function": "example_service_function",
        "operation": "example_operation"
    }, category=EventCategory.SYSTEM)

    try:
        # ✅ STEP 3: Log operation start
        logger.debug("🔍 Starting data validation", {
            "ecosystem_id": ecosystem_id,
            "param1_length": len(param1),
            "param2_value": param2
        })

        # ✅ STEP 4: Validate inputs
        if not param1 or param2 <= 0:
            logger.warning("⚠️ Invalid input parameters", {
                "ecosystem_id": ecosystem_id,
                "param1_empty": not param1,
                "param2_invalid": param2 <= 0
            })
            raise ValueError("Invalid parameters")

        # ✅ STEP 5: Log successful validation
        logger.info("✅ Input validation passed", {
            "ecosystem_id": ecosystem_id,
            "validation_success": True,
            "function": "example_service_function"
        })

        # ✅ STEP 6: Log business logic start
        logger.debug("⚙️ Processing business logic", {
            "ecosystem_id": ecosystem_id,
            "processing_stage": "data_transformation"
        })

        # Main business logic here
        result = process_business_logic(param1, param2)

        # ✅ STEP 7: Log business logic completion
        logger.info("⚙️ Business logic completed", {
            "ecosystem_id": ecosystem_id,
            "result_size": len(str(result)),
            "processing_success": True,
            "function": "example_service_function"
        })

        # ✅ STEP 8: Log successful completion
        logger.info("✅ Function completed: example_service_function", {
            "ecosystem_id": ecosystem_id,
            "result_summary": str(result)[:100],  # Truncate for brevity
            "success": True,
            "function": "example_service_function",
            "operation": "example_operation"
        }, category=EventCategory.SYSTEM)

        return result

    except ValueError as ve:
        # ✅ STEP 9: Log validation errors
        logger.log_error(ve, {
            "ecosystem_id": ecosystem_id,
            "param1": param1,
            "param2": param2,
            "error_type": "validation_error",
            "function": "example_service_function",
            "operation": "example_operation"
        }, severity=ErrorSeverity.MEDIUM, category=EventCategory.SYSTEM)
        raise

    except Exception as e:
        # ✅ STEP 10: Log unexpected errors
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "param1": param1,
            "param2": param2,
            "error_stage": "business_logic",
            "function": "example_service_function",
            "operation": "example_operation"
        }, category=EventCategory.SYSTEM)
        raise

# Template for database operations
def example_database_function(record_id: int, data: dict, ecosystem_id: int = 1):
    """
    Example database function with comprehensive logging.
    """

    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # ✅ DATABASE INTENT LOGGING
    logger.info("💾 Database operation: update_record", {
        "ecosystem_id": ecosystem_id,
        "record_id": record_id,
        "data_keys": list(data.keys()),
        "operation_type": "UPDATE",
        "table": "example_table",
        "function": "example_database_function"
    }, category=EventCategory.DATABASE)

    try:
        # ✅ DATABASE CONNECTION LOGGING
        logger.debug("🔌 Opening database connection", {
            "ecosystem_id": ecosystem_id,
            "connection_type": "write"
        })

        db = SessionLocal()

        # ✅ QUERY LOGGING
        logger.debug("🔍 Executing database query", {
            "ecosystem_id": ecosystem_id,
            "query_type": "UPDATE",
            "table": "example_table",
            "record_id": record_id
        })

        # Database operations
        record = db.query(ExampleModel).filter_by(id=record_id).first()

        if record:
            # ✅ UPDATE LOGGING
            logger.info("📝 Updating existing record", {
                "ecosystem_id": ecosystem_id,
                "record_id": record_id,
                "existing_data_summary": str(record)[:100],
                "update_fields": list(data.keys())
            })

            # Apply updates
            for key, value in data.items():
                setattr(record, key, value)

            record.updated_at = datetime.utcnow()
        else:
            # ✅ CREATE LOGGING
            logger.info("➕ Creating new record", {
                "ecosystem_id": ecosystem_id,
                "record_id": record_id,
                "create_fields": list(data.keys())
            })

            record = ExampleModel(**data)
            db.add(record)

        # ✅ COMMIT LOGGING
        logger.debug("💾 Committing database transaction", {
            "ecosystem_id": ecosystem_id,
            "transaction_size": "single_record"
        })

        db.commit()

        # ✅ COMMIT SUCCESS LOGGING
        logger.info("💾 Database commit successful", {
            "ecosystem_id": ecosystem_id,
            "record_id": record_id,
            "commit_operation": "record_update",
            "function": "example_database_function"
        })

        # ✅ REFRESH LOGGING
        db.refresh(record)
        logger.debug("🔄 Database refresh completed", {
            "ecosystem_id": ecosystem_id,
            "record_id": record_id
        })

        # ✅ CONNECTION CLOSE LOGGING
        db.close()
        logger.debug("🔌 Database connection closed", {
            "ecosystem_id": ecosystem_id
        })

        return record

    except Exception as e:
        # ✅ DATABASE ERROR LOGGING
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "record_id": record_id,
            "data": data,  # Sanitized
            "operation_type": "UPDATE",
            "table": "example_table",
            "function": "example_database_function"
        }, category=EventCategory.DATABASE)

        # ✅ ROLLBACK LOGGING
        try:
            db.rollback()
            logger.info("🔄 Database rollback executed", {
                "ecosystem_id": ecosystem_id,
                "rollback_reason": "update_error"
            })
        except Exception as rollback_error:
            logger.error(f"❌ Rollback failed: {rollback_error}")

        raise

# Template for API endpoints
@router.post("/api/example-endpoint")
@performance_logger("api_example_endpoint")
async def example_api_endpoint(
    request_data: dict,
    request: Request,
    ecosystem_id: int = Depends(get_current_ecosystem_id),
    current_user: User = Depends(current_active_user)
):
    """
    Example API endpoint with comprehensive logging.
    """

    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))
    logger.set_user_context(user_id=str(current_user.id), ecosystem_id=str(ecosystem_id))

    # ✅ API REQUEST LOGGING
    logger.info("🌐 API Request: POST /api/example-endpoint", {
        "user_id": current_user.id,
        "ecosystem_id": ecosystem_id,
        "request_size": len(str(request_data)),
        "request_headers_count": len(request.headers),
        "endpoint": "/api/example-endpoint",
        "method": "POST",
        "function": "example_api_endpoint"
    }, category=EventCategory.API)

    try:
        # ✅ PERMISSION CHECK LOGGING
        logger.debug("🔒 Checking user permissions", {
            "user_id": current_user.id,
            "ecosystem_id": ecosystem_id,
            "permission_type": "api_access"
        })

        if not current_user.is_active:
            logger.warning("🚫 Inactive user attempted API access", {
                "user_id": current_user.id,
                "ecosystem_id": ecosystem_id,
                "access_denied_reason": "user_inactive"
            }, category=EventCategory.SECURITY)
            raise HTTPException(status_code=403, detail="User inactive")

        # ✅ PERMISSION SUCCESS LOGGING
        logger.info("✅ Permission validation passed", {
            "user_id": current_user.id,
            "ecosystem_id": ecosystem_id,
            "permission_granted": True
        })

        # ✅ BUSINESS LOGIC LOGGING
        logger.debug("⚙️ Processing API request", {
            "user_id": current_user.id,
            "ecosystem_id": ecosystem_id,
            "request_processing": "started"
        })

        result = process_api_request(request_data, current_user.id, ecosystem_id)

        # ✅ API RESPONSE LOGGING
        logger.info("✅ API Response: POST /api/example-endpoint", {
            "user_id": current_user.id,
            "ecosystem_id": ecosystem_id,
            "response_status": 200,
            "response_size": len(str(result)),
            "processing_successful": True,
            "endpoint": "/api/example-endpoint",
            "method": "POST"
        }, category=EventCategory.API)

        return result

    except HTTPException:
        # HTTP exceptions are already logged by middleware
        raise

    except Exception as e:
        # ✅ API ERROR LOGGING
        logger.log_error(e, {
            "user_id": current_user.id,
            "ecosystem_id": ecosystem_id,
            "endpoint": "/api/example-endpoint",
            "method": "POST",
            "error_stage": "api_processing",
            "function": "example_api_endpoint"
        }, category=EventCategory.API)
        raise HTTPException(status_code=500, detail="Internal server error")

# Template for async functions
async def example_async_function(data: dict, ecosystem_id: int = 1):
    """
    Example async function with comprehensive logging.
    """

    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # ✅ ASYNC FUNCTION ENTRY LOGGING
    logger.info("🔄 Async function start: example_async_function", {
        "ecosystem_id": ecosystem_id,
        "data_type": type(data).__name__,
        "data_size": len(str(data)),
        "is_async": True,
        "function": "example_async_function",
        "operation": "async_processing"
    }, category=EventCategory.SYSTEM)

    try:
        # ✅ ASYNC OPERATION LOGGING
        logger.debug("⚙️ Starting async operations", {
            "ecosystem_id": ecosystem_id,
            "operation_count": 3
        })

        # Async operations
        step1_result = await async_step_one(data)
        step2_result = await async_step_two(step1_result)
        final_result = await async_step_three(step2_result)

        # ✅ ASYNC COMPLETION LOGGING
        logger.info("✅ Async function completed: example_async_function", {
            "ecosystem_id": ecosystem_id,
            "result_type": type(final_result).__name__,
            "processing_success": True,
            "function": "example_async_function",
            "operation": "async_processing"
        }, category=EventCategory.SYSTEM)

        return final_result

    except Exception as e:
        # ✅ ASYNC ERROR LOGGING
        logger.log_error(e, {
            "ecosystem_id": ecosystem_id,
            "data": data,  # Sanitized
            "async_operation": "multi_step_processing",
            "function": "example_async_function",
            "operation": "async_processing"
        }, category=EventCategory.SYSTEM)
        raise

# Template for error handling
class ExampleErrorHandler:
    """Example error handler with comprehensive logging."""

    def __init__(self, ecosystem_id: int):
        self.ecosystem_id = ecosystem_id
        self.logger = get_logger(__name__)
        self.logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    def handle_with_retry(self, operation_func, max_retries: int = 3):
        """
        Execute operation with retry logic and comprehensive logging.
        """

        # ✅ RETRY LOGIC LOGGING
        logger.info("🔄 Starting operation with retry logic", {
            "ecosystem_id": self.ecosystem_id,
            "max_retries": max_retries,
            "operation": operation_func.__name__
        })

        last_exception = None

        for attempt in range(max_retries + 1):
            try:
                # ✅ ATTEMPT LOGGING
                logger.debug(f"🔄 Attempt {attempt + 1}/{max_retries + 1}", {
                    "ecosystem_id": self.ecosystem_id,
                    "attempt_number": attempt + 1,
                    "max_attempts": max_retries + 1
                })

                result = operation_func()

                # ✅ SUCCESS LOGGING
                logger.info("✅ Operation completed successfully", {
                    "ecosystem_id": self.ecosystem_id,
                    "attempts_taken": attempt + 1,
                    "operation": operation_func.__name__
                })

                return result

            except Exception as e:
                last_exception = e

                # ✅ RETRY LOGGING
                logger.warning(f"⚠️ Attempt {attempt + 1} failed", {
                    "ecosystem_id": self.ecosystem_id,
                    "attempt_number": attempt + 1,
                    "error_message": str(e),
                    "error_type": type(e).__name__
                })

                if attempt < max_retries:
                    logger.info(f"🔄 Retrying operation (attempt {attempt + 2})", {
                        "ecosystem_id": self.ecosystem_id,
                        "next_attempt": attempt + 2
                    })

        # ✅ FINAL FAILURE LOGGING
        logger.error("❌ All retry attempts failed", {
            "ecosystem_id": self.ecosystem_id,
            "total_attempts": max_retries + 1,
            "final_error": str(last_exception),
            "error_type": type(last_exception).__name__
        })

        raise last_exception

# Template for security event logging
def log_security_event(event_type: str, user_id: int, ecosystem_id: int, details: dict):
    """
    Log security events with appropriate categorization.
    """

    logger = get_logger(__name__)
    logger.set_tenant_context(ecosystem_id=str(ecosystem_id))

    # ✅ SECURITY EVENT LOGGING
    logger.info(f"🔐 Security Event: {event_type}", {
        "ecosystem_id": ecosystem_id,
        "user_id": user_id,
        "event_type": event_type,
        "ip_address": details.get("ip_address"),
        "user_agent": details.get("user_agent", "")[:100],  # Truncate for privacy
        "security_context": {
            "event_severity": "high" if event_type in ["login_failed", "suspicious_activity"] else "medium",
            "requires_investigation": event_type in ["suspicious_activity", "brute_force_attempt"],
            "alert_triggered": event_type in ["multiple_failed_logins", "unauthorized_access"]
        },
        "function": "log_security_event",
        "operation_type": "security_monitoring"
    }, category=EventCategory.SECURITY)

    # ✅ SECURITY ALERTS
    if event_type in ["login_failed", "suspicious_activity", "brute_force_attempt"]:
        logger.warning(f"🚨 Security Alert: {event_type}", {
            "ecosystem_id": ecosystem_id,
            "user_id": user_id,
            "event_type": event_type,
            "alert_severity": "high",
            "requires_investigation": True,
            "function": "log_security_event"
        }, category=EventCategory.SECURITY)

# Usage examples:

if __name__ == "__main__":
    # Example usage of the templates
    print("This is a template file. Copy and adapt these patterns for your functions.")

    # Example of how to use the templates:
    # 1. Copy the function template
    # 2. Replace function names and parameters
    # 3. Add your business logic
    # 4. Ensure all logging calls are included
    # 5. Test the logging output

    print("✅ Template loaded successfully!")
    print("📖 Use these patterns for all new functions in LaborForge")
