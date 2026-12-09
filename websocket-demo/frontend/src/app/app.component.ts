import { Component, OnDestroy, OnInit, inject, signal } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { Subscription } from 'rxjs';
import { ChatService } from './chat.service';

@Component({
  selector: 'app-root',
  standalone: true,
  imports: [FormsModule],
  template: `
    <h1>WebSocket Chat</h1>
    <ul>
      @for (m of messages(); track $index) {
        <li>{{ m }}</li>
      }
    </ul>
    <input [(ngModel)]="text" (keyup.enter)="send()" placeholder="Nachricht..." />
    <button (click)="send()">Senden</button>
  `,
})
export class AppComponent implements OnInit, OnDestroy {
  private chat = inject(ChatService);
  private sub?: Subscription;

  messages = signal<string[]>([]);
  text = '';

  ngOnInit(): void {
    this.sub = this.chat.messages.subscribe((m) =>
      this.messages.update((list) => [...list, m])
    );
    this.chat.connect();
  }

  send(): void {
    if (!this.text.trim()) return;
    this.chat.send(this.text);
    this.text = '';
  }

  ngOnDestroy(): void {
    this.sub?.unsubscribe();
    this.chat.disconnect();
  }
}
