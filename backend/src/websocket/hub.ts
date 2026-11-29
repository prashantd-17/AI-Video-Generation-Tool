import { Server as HttpServer } from 'node:http';
import { WebSocketServer, WebSocket } from 'ws';

export class StudioWsHub {
  private wss: WebSocketServer;

  constructor(server: HttpServer) {
    this.wss = new WebSocketServer({ server, path: '/ws' });
    this.wss.on('connection', (socket) => {
      socket.send(
        JSON.stringify({
          type: 'connected',
          timestamp: Date.now(),
          message: 'Connected to Local AI Video Studio live telemetry',
        })
      );
    });
  }

  broadcast(event: string, payload: unknown): void {
    const raw = JSON.stringify({ type: event, timestamp: Date.now(), data: payload });
    for (const client of this.wss.clients) {
      if (client.readyState === WebSocket.OPEN) {
        client.send(raw);
      }
    }
  }
}
