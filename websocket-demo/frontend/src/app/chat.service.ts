import { Injectable } from '@angular/core';
import { Observable, Subject } from 'rxjs';

@Injectable({ providedIn: 'root' })
export class ChatService {
  private socket?: WebSocket;
  private messages$ = new Subject<string>();

  get messages(): Observable<string> {
    return this.messages$.asObservable();
  }

  connect(url = 'ws://localhost:8080/ws'): void {
    this.socket = new WebSocket(url);
    this.socket.onmessage = (e) => this.messages$.next(e.data);
    this.socket.onclose = () => this.messages$.next('Verbindung getrennt');
  }

  send(text: string): void {
    if (this.socket?.readyState === WebSocket.OPEN) {
      this.socket.send(text);
    }
  }

  disconnect(): void {
    this.socket?.close();
  }
}
