# WebSocket Demo (Spring Boot + Angular)

## Backend
```bash
cd backend
mvn spring-boot:run        # läuft auf :8080, Endpoint ws://localhost:8080/ws
```

## Frontend
Mit Angular CLI (v17+) ein Projekt anlegen und die Dateien aus `frontend/src/app/` ersetzen:
```bash
npx @angular/cli@latest new ws-frontend --standalone --routing=false --style=css
cp frontend/src/app/*.ts ws-frontend/src/app/
cd ws-frontend && ng serve     # läuft auf :4200
```

Dann zwei Browser-Tabs auf `http://localhost:4200` öffnen und chatten.
