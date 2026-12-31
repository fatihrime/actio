"""Builds the FastAPI application. ``uvicorn --factory`` calls :func:`create_app`, or
:func:`create_app_with_worker` for the API with the worker inside it."""

import asyncio
import multiprocessing
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI

from actio import __version__, worker
from actio.api import catalog as catalog_routes
from actio.api import (
    conversations,
    documents,
    gateway,
    health,
    identity,
    inbox,
    keys,
    metrics,
    problems,
    turns,
    usage,
)
from actio.api import whatsapp as whatsapp_routes
from actio.api.body import BodiesAtOnce
from actio.api.dependencies import get_clock, get_new_id
from actio.api.metrics import CountedRequests, Counts
from actio.api.no_store import NoStore
from actio.api.request_ids import NamedRequests
from actio.api.same_origin import SameOriginOnly
from actio.catalog import Catalog, open_catalog
from actio.channels.telegram import Telegram, TelegramBot
from actio.channels.whatsapp import WhatsApp, WhatsAppNumber, setup_of
from actio.chat import tools
from actio.chat.events import TurnEvents
from actio.chat.readers import TurnReaders
from actio.chat.running import TurnRunner
from actio.chat.tools import Toolbox
from actio.core import alive
from actio.core.fetching import Fetcher
from actio.core.resources import Resources, open_resources
from actio.core.searching import Searcher
from actio.core.settings import Settings
from actio.core.signals import on_stop_signal
from actio.identity.passwords import Passwords
from actio.usage.limits import UsageLimits
from actio.usage.plans import Plans
from actio.usage.plans import load as load_plans

DESCRIPTION = """\
Actio's HTTP API, which its web app is built on.

- **Sessions.** A route needs a session, a guest's included: all but the health checks,
  the routes that start a session, `DELETE /api/session`, those that take an API key,
  and the WhatsApp webhook, which Meta's servers call. A session lives in a cookie:
  start one with `POST /api/session/guest`. Without one the answer is 401.
- **API keys.** An account makes them in its session, with `POST /api/keys` and its
  password, which counts as a password attempt as a login does, as many as its plan
  allows, and that answer is the only one that holds a key whole. A request
  sends a key as `Authorization: Bearer act_…` or in `x-api-key`. `GET /api/key`, which
  says what the key is, and the routes under `/v1`, which list the models on offer and
  answer a chat completion in the form OpenAI's API has, and answer a message and count
  a request's tokens in the form Anthropic's has, take a key and no session: without a
  key that is known the answer is 401, and 403 when the plan of the key's account allows
  none.
- **Errors.** Every error is an RFC 9457 problem document (`application/problem+json`):
  see the `Problem` schema. Under `/v1/` it is OpenAI's error instead, which OpenAI's
  SDKs read: see `OpenAIErrorResponse`; and on `/v1/messages` and every path below it,
  Anthropic's, which Anthropic's SDKs read: see `AnthropicErrorResponse`. Every answer
  under `/v1/`, an error or not, names its request by an id, which the server's log
  names it by too: in `request-id` on `/v1/messages` and every path below it, and in
  `x-request-id` on the rest of `/v1/`, as each family of SDKs reads it. An error on the
  messages' paths says it in its body too, as `request_id`. A request that changes
  something, sent by a page on another site, is answered 403.
- **Answers from a model** are streamed: see `POST /api/conversations/{id}/turns`. An
  answer is written whether or not anyone reads along. It can be joined again, and
  stopped, by the turn's id. A program with an API key is given an answer at
  `POST /v1/chat/completions`, or at `POST /v1/messages`, whole or as it is written,
  counted against the usage limits of the key's account as a turn is.
- **Usage is limited** per session and per week. `GET /api/usage` says how much is
  left, and a question that no longer fits is answered 429, with when it will. A plan
  may also limit how many answers are written for one account at once, and an account
  reads along with only so many at once: past either, the answer is 429 too.
"""


def create_app(
    settings: Settings | None = None,
    *,
    passwords: Passwords | None = None,
    catalog: Catalog | None = None,
    plans: Plans | None = None,
    with_worker: bool = False,
    toolbox: Toolbox | None = None,
    telegram: Telegram | None = None,
    whatsapp: WhatsApp | None = None,
) -> FastAPI:
    """The application. Without `settings`, they are read from the environment.

    Tests replace six parts: `passwords`, with a cheap hasher, `catalog`, with models
    served by a fake, `plans`, with limits a test can reach, `toolbox`, with tools
    of their own, and `telegram` and `whatsapp`, with a client of Telegram's Bot API and
    one of Meta's WhatsApp Cloud API that reach stand-ins of theirs. Without them, the
    models file and the plans file are read when the app starts, and a mistake in either
    stops the app from starting, a turn that asks for tools is offered the shipped ones
    (`tools.shipped`), with the one fetcher the app reads the web through, and the web
    search where the settings name one (`searxng_url`), the bot, where the settings have
    its token, asks Telegram, and the WhatsApp number, where they have its four settings,
    asks Meta, or the stand-in at the address they name in its place (`whatsapp_api_url`).

    `with_worker` runs the worker inside the app, on the app's resources and its
    catalog, for as long as the app runs (`actio.worker.run_inside`), and `/api/readyz`
    says whether it works.

    With a Telegram bot's token (`telegram_bot_token`), the app answers the private text
    messages the bot is sent, for as long as it runs (`actio.channels.telegram`, ADR
    0077): it starts without waiting for Telegram, and stops polling at the stop signal.
    Without one, nothing is polled, whatever `telegram` is.

    With the four settings of a WhatsApp number (`whatsapp_access_token`,
    `whatsapp_phone_number_id`, `whatsapp_app_secret`, `whatsapp_verify_token`), the app
    answers the text messages Meta delivers to its webhook (`actio.api.whatsapp`,
    `actio.channels.whatsapp`, ADR 0083), as the bot's: it starts without waiting for
    them, and begins no new turn at the stop signal. With some and not all, the channel
    is off, one line says which are missing, and the app starts all the same; without
    them, the webhook answers 404, whatever `whatsapp` is.
    """
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            resources = await stack.enter_async_context(open_resources(settings))
            offered = catalog
            if offered is None:
                offered = await stack.enter_async_context(open_catalog(settings))
            # No load of a model the app started, and no ask about a model's status, is
            # left pending once it has shut down, whoever opened the catalog: one the app
            # was handed, as tests hand it one, is closed by whoever opened it, and maybe
            # only after the app.
            stack.push_async_callback(offered.stop_tasks)
            # Every model on offer must have a price, wherever the plans come from.
            names = [model.name for model in offered]
            if plans is None:
                priced = load_plans(settings.plans_file, models=names)
            else:
                priced = plans.require_prices_for(names)
            app.state.resources = resources
            app.state.catalog = offered
            if toolbox is None:
                # The one fetcher of the shipped tools, made once: its TLS context is the
                # costly part, the first time in a process. And the web search, where the
                # settings say where the installation's is.
                url = settings.searxng_url
                searcher = None if url is None else Searcher(url)
                app.state.toolbox = tools.shipped(Fetcher(), searcher)
            else:
                app.state.toolbox = toolbox
            app.state.usage = UsageLimits(resources.quota, priced)
            app.state.turn_events = TurnEvents(
                resources.valkey, prefix=f"{settings.valkey_prefix}:turn"
            )
            app.state.turn_runner = runner = TurnRunner()
            app.state.turn_readers = TurnReaders()
            # On the app's own catalog: a title waits at the same gate as the answers.
            inside = _WorkerInside(settings, resources, offered) if with_worker else None
            # What the readiness probe asks whether the worker works: nothing, in an
            # app that runs none.
            app.state.worker_works = inside.works if inside is not None else None
            if inside is not None:
                # It ends before the resources are closed: the job in hand uses them.
                stack.push_async_callback(inside.ended)
            bot = _bot(app, settings, resources, offered, runner, telegram)
            if bot is not None:
                # After the answers being written are recorded, and before the resources
                # are closed: a chat's last reply is sent from the record, and settled.
                stack.push_async_callback(bot.ended)
            # What the webhook's routes ask: `None` where the channel is off.
            app.state.whatsapp = number = _number(
                app, settings, resources, offered, runner, whatsapp
            )
            if number is not None:
                stack.push_async_callback(number.ended)  # as the bot's, and for its reason
            # What the inbox's routes send to a chat through, by the chat's channel and the
            # installation's account on it: the channels that run here, and no other.
            answering = [each.replies for each in (bot, number) if each is not None]
            app.state.channels = {(each.channel, each.account): each for each in answering}
            # The web server tells the application to shut down only after the
            # requests it was answering have ended. The answers being written have to
            # hear it sooner, so that they end while their readers are still there.
            # So does the worker: the job in hand gets its grace while the web server
            # waits for its requests, not after. And the bot polls no more, nor does
            # either channel begin a turn.
            loop = asyncio.get_running_loop()

            def told_to_stop() -> None:
                # Inside a signal handler: only notes for the loop are left here.
                loop.call_soon_threadsafe(runner.stopping)
                if inside is not None:
                    loop.call_soon_threadsafe(inside.stop)
                if bot is not None:
                    loop.call_soon_threadsafe(bot.stop)
                if number is not None:
                    loop.call_soon_threadsafe(number.stop)

            # uvicorn takes a SIGINT that follows another signal for "quit at once", and
            # then never shuts the application down: nothing below would run. A server
            # that uvicorn started from another process, as its reloader does, is told
            # to stop several times over: by that process, by the terminal, and by
            # whatever runs the two, as concurrently does in `make dev`. There the first
            # signal counts, and later ones change nothing.
            started_by_another = multiprocessing.parent_process() is not None
            stack.callback(on_stop_signal(told_to_stop, once=started_by_another))
            # Registered after the rest, so it runs before it on the way out: whatever
            # is still being written is ended and recorded while the database is still
            # open.
            stack.push_async_callback(runner.drain)
            if inside is not None:
                # Before that, the worker is told to stop, if nothing told it yet: its
                # grace and the answers' run together.
                stack.callback(inside.stop)
            if bot is not None:
                # And the bot: no new turn is begun while the running ones end.
                stack.callback(bot.stop)
                bot.start()
            if number is not None:
                stack.callback(number.stop)  # and the WhatsApp number, for that reason
                number.start()
            yield

    app = FastAPI(
        title="Actio",
        version=__version__,
        description=DESCRIPTION,
        # An operation is named after its route's function, such as `start_turn`:
        # the names are part of the recorded description (apps/api/openapi.json).
        generate_unique_id_function=lambda route: route.name,
        # The reverse proxy sends /api/* to this service and everything else to the
        # web app, so the API docs live under /api too.
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        # The docs page signs in to nothing by OAuth. Left out, the framework adds a page
        # for such a sign-in to come back to, /docs/oauth2-redirect, which nobody listed
        # and the proxy never sends here.
        swagger_ui_oauth2_redirect_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.passwords = passwords or Passwords()
    # The app's own counts, from when it is made: two apps in one process count apart.
    app.state.counts = counts = Counts()
    # The description says what the gateway streams too, which isn't an error.
    problems.install(app, also=gateway.describe_streams)
    # Added first, so it is the innermost: a request refused by one outside it takes
    # nothing of the room for bodies.
    app.add_middleware(BodiesAtOnce, but=documents.PATH)
    app.add_middleware(SameOriginOnly, origin=settings.public_url)
    # After it, so it is outside it: the refusal of a request from another site's page
    # says that nothing may keep it too.
    app.add_middleware(NoStore)
    # After both, so it is outside them: that refusal is counted too. Inside the one
    # added last, which names a request before anything else of the app runs.
    app.add_middleware(CountedRequests, counts=counts)
    # Added last, so it is the outermost of the app's own: a request on the gateway is
    # named before anything else of the app runs, and no answer made inside the app
    # leaves without its id. The 500 of a mistake nobody caught is sent outside it, and
    # says the id itself (`problems.install`).
    app.add_middleware(NamedRequests)
    app.include_router(health.router)
    app.include_router(identity.router)
    app.include_router(keys.router)
    app.include_router(conversations.router)
    app.include_router(turns.router)
    app.include_router(catalog_routes.router)
    app.include_router(usage.router)
    app.include_router(documents.router)
    app.include_router(gateway.router)
    app.include_router(whatsapp_routes.router)
    app.include_router(inbox.router)
    app.include_router(metrics.router)
    return app


def _bot(
    app: FastAPI,
    settings: Settings,
    resources: Resources,
    catalog: Catalog,
    runner: TurnRunner,
    telegram: Telegram | None,
) -> TelegramBot | None:
    """The installation's Telegram bot, where the settings have its token: `None`
    otherwise. It reads the time and makes ids as the routes do, through the app's own
    `Clock` and `NewId`, which a test sets."""
    token = settings.telegram_bot_token
    if token is None:
        return None
    clock = app.dependency_overrides.get(get_clock, get_clock)()
    new_id = app.dependency_overrides.get(get_new_id, get_new_id)()
    return TelegramBot(
        telegram if telegram is not None else Telegram(token.get_secret_value()),
        settings=settings,
        resources=resources,
        catalog=catalog,
        usage=app.state.usage,
        runner=runner,
        clock=clock,
        new_id=new_id,
    )


def _number(
    app: FastAPI,
    settings: Settings,
    resources: Resources,
    catalog: Catalog,
    runner: TurnRunner,
    whatsapp: WhatsApp | None,
) -> WhatsAppNumber | None:
    """The installation's WhatsApp number, where the settings have its four settings:
    `None` otherwise, and where they have some and not all, one line says which are
    missing (`setup_of`). Its client asks Meta, or the address the settings name in
    Meta's place, which a line says. It reads the time and makes ids as the routes do,
    through the app's own `Clock` and `NewId`, which a test sets."""
    setup = setup_of(settings)
    if setup is None:
        return None
    clock = app.dependency_overrides.get(get_clock, get_clock)()
    new_id = app.dependency_overrides.get(get_new_id, get_new_id)()
    token = setup.access_token.get_secret_value()
    return WhatsAppNumber(
        whatsapp if whatsapp is not None else WhatsApp(token, setup.phone_number_id, api=setup.api),
        setup=setup,
        settings=settings,
        resources=resources,
        catalog=catalog,
        usage=app.state.usage,
        runner=runner,
        clock=clock,
        new_id=new_id,
    )


def create_app_with_worker() -> FastAPI:
    """The application with the worker inside it: `actio --role all`. uvicorn calls a
    factory without arguments, by its name, so this one stands apart."""
    return create_app(with_worker=True)


class _WorkerInside:
    """The worker, run in a task of the app's process, and told to stop once.

    It is told by cancelling that task. Procrastinate's worker takes the first
    cancellation as "take no new job, and give the one in hand its grace"
    (`jobs.SHUTDOWN_GRACE_S`). A second would cut that job off, and leave the worker on
    the queue's list of workers. So whoever tells it again changes nothing.

    Each time the worker says that it works, its beat is noted by the event loop's
    clock, which doesn't jump, for `works` to look at. Each time it ends with an error
    or can't work, the beat is forgotten.
    """

    def __init__(self, settings: Settings, resources: Resources, catalog: Catalog) -> None:
        self._clock = asyncio.get_running_loop().time
        self._last_beat = alive.LastBeat()
        self._task = asyncio.create_task(
            worker.run_inside(
                settings,
                resources,
                catalog,
                on_beat=self._beat,
                on_stopped=self._last_beat.forget,
            ),
            name="worker",
        )
        self._told = False

    def _beat(self) -> None:
        self._last_beat.beat(self._clock())

    def works(self) -> bool:
        """Whether the worker works now: it said so within `alive.STALE_AFTER_S`, as the
        worker's file has to be touched for its container to be healthy, and hasn't
        ended with an error or found that it can't work since."""
        return self._last_beat.fresh(now=self._clock())

    def stop(self) -> None:
        """Tell the worker to stop, the first time only."""
        if not self._told:
            self._told = True
            self._task.cancel()

    async def ended(self) -> None:
        """Tell the worker to stop, if nothing told it yet, and wait until it has.

        Without a time limit: told to stop while its database is away, Procrastinate
        waits 30 seconds for a connection, as the worker's own process does, and
        whatever stops the process cuts that short."""
        self.stop()
        await asyncio.wait({self._task})
