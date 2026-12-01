"""Bounded recovery of an empty, owned home page before accepting text jobs."""
import asyncio
import json
import logging

LOG = logging.getLogger('hitel.startup')
STATE = """JSON.stringify({home:location.origin==='https://chatgpt.com'&&location.pathname==='/',
 ready:document.readyState,body:!!document.body,
 text_chars:(document.body?.innerText||'').trim().length,
 main_count:document.querySelectorAll('main').length,
 editor_count:document.querySelectorAll('textarea,[contenteditable=true]').length,
 message_count:document.querySelectorAll('[data-message-role],[data-message-author-role]').length,
 dialog_count:document.querySelectorAll('[role=dialog],iframe').length})"""


def empty_home(state):
    return (state.get('home') is True and state.get('ready') == 'complete'
            and state.get('body') is True
            and all(state.get(k) == 0 for k in
                    ('text_chars', 'main_count', 'editor_count', 'message_count', 'dialog_count')))


async def prepare_composer(driver, timeout=45, empty_wait=10, poll_interval=.5):
    """Reload at most once, only after an empty home remains observable.

    Never reload a conversation, login/challenge screen, or another owner's tab.
    This runs during initialization, before job admission; it never sends text.
    A false return keeps normal readiness checks in charge (manual login remains
    possible). It does not turn transport connectivity into send readiness.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    empty_since = None
    reloaded = False
    last = {}
    async def bounded(awaitable):
        return await asyncio.wait_for(awaitable, max(.001, min(3, deadline-loop.time())))
    while loop.time() < deadline:
        try:
            if await bounded(driver._has_composer()):
                LOG.info('STARTUP_DOM_READY reloaded=%s', reloaded)
                return True
            last = json.loads(await bounded(driver._js_strict(STATE)))
            eligible = (getattr(driver, '_owns_target', False) is True
                        and getattr(driver, '_current_conv_id', None) is None
                        and empty_home(last))
            if not eligible:
                empty_since = None
            elif empty_since is None:
                empty_since = loop.time()
            elif not reloaded and loop.time()-empty_since >= empty_wait:
                # Mark before issuing CDP: an uncertain reload is never repeated.
                reloaded = True
                LOG.warning('STARTUP_EMPTY_HOME_RELOAD %s', json.dumps(last))
                await bounded(driver._cdp('Page.reload', {}))
        except Exception as exc:
            empty_since = None
            LOG.warning('STARTUP_DOM_PROBE_ERROR type=%s', type(exc).__name__)
        await asyncio.sleep(min(poll_interval, max(0, deadline-loop.time())))
    LOG.warning('STARTUP_DOM_NOT_READY reloaded=%s structure=%s', reloaded, json.dumps(last))
    return False
