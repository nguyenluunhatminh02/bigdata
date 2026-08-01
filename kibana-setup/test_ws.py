import asyncio
import json
import websockets

async def test():
    ws = await websockets.connect('ws://localhost:9000')
    data = json.loads(await ws.recv())
    print(f'Connected! Data keys: {list(data.keys())}')
    print(f'Stats total: {data["stats"]["total"]}')
    print(f'Anomaly: {data.get("anomaly")}')
    print(f'Comments: {len(data.get("comments", []))}')
    await ws.close()

asyncio.run(test())
