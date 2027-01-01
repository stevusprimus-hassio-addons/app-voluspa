"""Exercise the UI's generated YAML with real Core and a simulated Supervisor."""
import asyncio
import re
from pathlib import Path

from aiohttp import ClientSession, web
from homeassistant.bootstrap import async_setup_hass
from homeassistant.components import persistent_notification
from homeassistant.runner import RuntimeConfig
from homeassistant.core import callback

KEY = "Bearer smoke-test-not-a-real-credential"
BASE = "http://local-voluspa:8787"
HEADERS = {"Authorization": KEY}


async def test(root):
    root.joinpath("secrets.yaml").write_text(f"voluspa_authorization: {KEY}\n")
    config = Path("/automation.yaml").read_text()
    trigger = re.search(r"entity_id: ([a-z_]+\.bell)", config)[1]
    root.joinpath("configuration.yaml").write_text(
        "homeassistant:\n  name: Voluspa Test\n  time_zone: UTC\n  country: US\n"
        "  latitude: 0\n  longitude: 0\n  elevation: 0\n  unit_system: metric\n"
        "  media_dirs:\n    local: /media\nhttp:\nmedia_source:\n"
        "persistent_notification:\n" + config
    )
    frame = Path("/fixture.png").read_bytes()
    hass = await async_setup_hass(RuntimeConfig(str(root), skip_pip=True))
    assert hass is not None
    await hass.async_start()
    await hass.async_block_till_done()
    results = asyncio.Queue()
    requests = []
    notices = {}
    camera_online = True
    notify = {"binary_sensor": "unknown", "input_button": "faces", "event": "errors"}[
        trigger.split(".")[0]
    ]

    @callback
    def notification(_update, entries):
        notices.update(entries)

    persistent_notification.async_register_callback(hass, notification)

    async def press(n):
        binary = trigger.startswith("binary_sensor.")
        hass.states.async_set(trigger, "off" if binary else "unknown")
        await asyncio.sleep(.05)
        hass.states.async_set(trigger, "on" if binary else f"2027-01-01T10:00:0{n}+00:00")
        await asyncio.sleep(.05)

    @callback
    def receive(event):
        results.put_nowait(event.data)

    hass.bus.async_listen("voluspa_result", receive)

    async def snapshot(request):
        assert request.headers["Authorization"] == "Bearer smoke-supervisor"
        requests.append(request.path)
        if not camera_online:
            raise web.HTTPServiceUnavailable()
        return web.Response(body=frame, content_type="image/png")

    async def publish(request):
        assert request.headers["Authorization"] == "Bearer smoke-supervisor"
        hass.bus.async_fire("voluspa_result", await request.json())
        return web.json_response({})

    proxy = web.Application()
    proxy.router.add_get("/core/api/camera_proxy/camera.front", snapshot)
    proxy.router.add_post("/core/api/events/voluspa_result", publish)
    runner = web.AppRunner(proxy)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 80).start()
    try:
        async with ClientSession(headers=HEADERS, raise_for_status=True) as client:
            for _ in range(50):
                async with client.get(BASE + "/ready", raise_for_status=False) as response:
                    if response.status == 200:
                        break
                await asyncio.sleep(.2)
            async with client.get(BASE + "/ready") as response:
                assert (await response.json())["status"] == "ready"
            assert hass.services.has_service("rest_command", "voluspa_front")
            print("Loaded", hass.states.async_entity_ids("automation"), flush=True)
            await press(1)
            if "mode: single" in config:
                # Press again immediately, before waiting for recognition.
                await press(2)
            result = await asyncio.wait_for(results.get(), 10)
            assert result["status"] == "completed" and result["source"] == "camera.front"
            assert len(result["faces"]) == 1 and result["faces"][0]["name"] is None
            assert result["faces"][0]["tags"] == [] and result["faces"][0]["greeting_name"] is None
            url = "http://127.0.0.1:8123" + result["notification_image"]
            user = await hass.auth.async_create_user("Media Tester", group_ids=["system-admin"])
            refresh = await hass.auth.async_create_refresh_token(user, client_id="https://test.invalid/")
            access = hass.auth.async_create_access_token(refresh)
            async with ClientSession() as media:
                async with media.get(url) as response:
                    assert response.status in (401, 403), response.status
                async with media.get(url, headers={"Authorization": "Bearer " + access}) as response:
                    assert response.status == 200 and (await response.read()).startswith(b"\xff\xd8")
            print("PASS: media requires authentication and serves JPEG", flush=True)
            event_id = result["event_id"]
            async with client.get(BASE + "/v1/events/" + event_id) as response:
                assert await response.json() == result
            # Replaying the same delivery should return the original event.
            async with client.post(BASE + "/v1/recognize", params={
                "camera": "camera.front", "request_id": result["request_id"]
            }) as response:
                assert (await response.json())["event_id"] == event_id
            await hass.async_block_till_done()
            assert len(requests) == 1
            assert ("voluspa_" + event_id in notices) == (notify != "errors"), notices
            if notify == "unknown":
                # Exercise the actual defaults and motion overlap against Core's event bus.
                started = asyncio.get_running_loop().time()
                for request_id in ("motion", "overlap"):
                    async with client.post(BASE + "/v1/sessions", json={
                        "profile": "front", "request_id": request_id
                    }) as response:
                        job = await response.json()
                        if request_id == "motion":
                            session = job["session_id"]
                        assert job["session_id"] == session
                        assert job["merged"] == (request_id == "overlap")
                result = await asyncio.wait_for(results.get(), 40)
                elapsed = asyncio.get_running_loop().time() - started
                assert result["session_id"] == session and result["attempts"] == 10
                assert result["profile"] == "front"
                assert result["outcome"] == "unknown" and result["selected_attempt"] == 1
                assert len(requests) == 11 and elapsed >= 19.9
                await hass.async_block_till_done()
                assert results.empty() and "voluspa_" + session in notices
                print(f"PASS: overlapping sessions, 10 attempts in {elapsed:.2f}s, one unknown", flush=True)
                requests.clear()
            before = len(requests)
            async with client.post(BASE + "/v1/references?name=Demo", data=frame) as response:
                assert response.status == 201
            if "mode: single" in config:
                # This fixture requests a two second cooldown.
                await asyncio.sleep(2.2)
                assert results.empty() and len(requests) == 1
            await press(3)
            result = await asyncio.wait_for(results.get(), 10)
            assert result["faces"][0]["name"] == "Demo"
            await hass.async_block_till_done()
            assert ("voluspa_" + result["event_id"] in notices) == (notify == "faces")
            assert len(requests) == before + 1
            async with client.post(BASE + "/v1/sessions", json={
                "camera": "camera.front", "request_id": "known", "initial_delay": 0
            }) as response:
                session = (await response.json())["session_id"]
            result = await asyncio.wait_for(results.get(), 10)
            assert result["session_id"] == session and result["outcome"] == "recognized"
            assert result["attempts"] == 1 and result["faces"][0]["name"] == "Demo"
            assert result["faces"][0]["tags"] == ["Greet", "DoorOpen"]
            assert result["faces"][0]["greeting_name"] == "Alex"
            camera_online = False
            async with client.post(BASE + "/v1/recognize", params={
                "camera": "camera.front", "request_id": "offline-test"
            }) as response:
                assert response.status == 202
            result = await asyncio.wait_for(results.get(), 10)
            assert "notification_image" not in result
            assert result["status"] == "failed" and result["error"] == "camera_unavailable"
            await hass.async_block_till_done()
            assert ("voluspa_" + result["event_id"] in notices) == (notify == "errors")
            print(f"PASS: {trigger} -> REST command -> camera -> unknown/known -> "
                  f"Core event -> {notify} notifications, replay and offline camera", flush=True)
    finally:
        await runner.cleanup()
        await hass.async_stop()


# The entire filesystem is discarded when the test container exits.
asyncio.run(test(Path("/tmp")))
