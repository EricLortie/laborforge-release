#!/usr/bin/env python3
"""
Script to manually run analytics collection tasks to populate dashboard data.
This should be run when the dashboard shows zeros because the scheduled tasks are paused.
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from modules.scheduler import TaskScheduler, TaskType, TaskPriority, TaskCategory
from modules.database import SessionLocal
import asyncio
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def run_analytics_tasks():
    """Run the analytics collection tasks manually"""
    
    # Initialize scheduler
    scheduler = TaskScheduler()
    
    # Create the analytics collection tasks
    tasks = [
        {
            "task_id": "manual_system_analytics_collection",
            "task_type": TaskType.SYSTEM_ANALYTICS_COLLECTION,
            "name": "Manual Platform Analytics Collection",
            "schedule": "0 */4 * * *",  # Not used for manual execution
            "priority": TaskPriority.HIGH,
            "category": TaskCategory.SYSTEM,
            "function_name": "collect_platform_analytics",
            "data": {"time_period": "daily"},
            "is_paused": False
        },
        {
            "task_id": "manual_ecosystem_analytics_collection", 
            "task_type": TaskType.ECOSYSTEM_ANALYTICS_COLLECTION,
            "name": "Manual Ecosystem Analytics Collection",
            "schedule": "0 */6 * * *",  # Not used for manual execution
            "priority": TaskPriority.HIGH,
            "category": TaskCategory.ECOSYSTEM,
            "function_name": "collect_ecosystem_analytics",
            "data": {"time_period": "daily"},
            "is_paused": False
        },
        {
            "task_id": "manual_system_cost_calculation",
            "task_type": TaskType.SYSTEM_COST_CALCULATION,
            "name": "Manual Cost Calculation",
            "schedule": "0 */6 * * *",  # Not used for manual execution
            "priority": TaskPriority.HIGH,
            "category": TaskCategory.SYSTEM,
            "function_name": "calculate_platform_costs",
            "data": {"period": "daily"},
            "is_paused": False
        }
    ]
    
    logger.info("Starting manual analytics collection...")
    
    for task_config in tasks:
        try:
            # Create task
            task = scheduler.scheduled_tasks.get(task_config["task_id"])
            if not task:
                from modules.scheduler import ScheduledTask
                task = ScheduledTask(**task_config)
                scheduler.scheduled_tasks[task.task_id] = task
            
            logger.info(f"Running task: {task.name}")
            
            # Execute the task
            if task.task_type == TaskType.SYSTEM_ANALYTICS_COLLECTION:
                result = await scheduler._execute_system_analytics_collection(task)
            elif task.task_type == TaskType.ECOSYSTEM_ANALYTICS_COLLECTION:
                result = await scheduler._execute_ecosystem_analytics_collection(task)
            elif task.task_type == TaskType.SYSTEM_COST_CALCULATION:
                result = await scheduler._execute_system_cost_calculation(task)
            else:
                logger.warning(f"Unknown task type: {task.task_type}")
                continue
            
            if "error" in result:
                logger.error(f"Task {task.name} failed: {result['error']}")
            else:
                logger.info(f"Task {task.name} completed successfully")
                
        except Exception as e:
            logger.error(f"Failed to run task {task_config['name']}: {e}")
    
    logger.info("Manual analytics collection completed!")

if __name__ == "__main__":
    asyncio.run(run_analytics_tasks()) 