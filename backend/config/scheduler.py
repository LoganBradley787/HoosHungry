import logging
import os
import sys
import tempfile

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from django.conf import settings
from django.core.management import call_command

logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler(timezone='America/New_York')
_lock_file = None


def scrape_menus_job():
    """The daily load: every location's hours, the menu check, and the menus."""
    logger.info("Scheduler triggered: running scrape_menus --all-locations")
    call_command('scrape_menus', all_locations=True)


def _lock(handle):
    """Take an exclusive, non-blocking lock on an open file. Raises OSError if held."""
    if os.name == 'nt':
        import msvcrt
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)


def start():
    global _lock_file
    if not settings.ENABLE_SCHEDULER:
        logger.info("Scheduler disabled (set ENABLE_SCHEDULER=True to enable)")
        return
    if 'test' in sys.argv[1:2]:
        return
    if scheduler.running:
        return
    # Use a file lock so only one gunicorn worker starts the scheduler
    lock_path = os.path.join(tempfile.gettempdir(), 'scheduler.lock')
    _lock_file = open(lock_path, 'w')
    try:
        _lock(_lock_file)
    except OSError:
        _lock_file.close()
        _lock_file = None
        logger.info("Scheduler already running in another worker, skipping")
        return
    scheduler.add_job(
        scrape_menus_job,
        trigger=CronTrigger(hour=0, minute=0),
        id='scrape_menus_daily',
        replace_existing=True,
    )
    scheduler.start()
    logger.info("Scheduler started: scrape_menus --all-locations scheduled daily at 12:00 AM ET")
