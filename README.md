# Actimo Bot — Lector automatico de noticias

Lee automaticamente las noticias pendientes en Actimo hasta llegar al 100%.

## Estructura

```
actimo-reader/
├── main.py              <- Punto de entrada (CLI)
├── config.json          <- Parametros configurables
├── requirements.txt
├── setup.bat            <- Instalacion (ejecutar una vez)
├── run.bat              <- Atajo para "python main.py"
├── run_schedule.bat     <- Atajo para modo scheduler diario
├── bot/
│   ├── auth.py          <- Login + OTP (stdin) + sesion persistente
│   ├── news.py          <- Lectura de articulos pendientes
│   ├── runner.py        <- Ciclo completo de ejecucion
│   ├── scheduler.py     <- APScheduler diario
│   ├── config.py        <- Carga/guarda config.json
│   └── logger.py        <- Logs a consola + archivo rotativo
├── session/             <- Creado automaticamente
│   ├── state.json       <- Sesion guardada (cookies/localStorage)
│   └── last_run.json    <- Resultado de la ultima ejecucion
└── logs/
    └── actimo.log       <- Logs rotativos (max 1MB x 3 backups)
```

## Instalacion

Ejecuta el script de instalacion (una vez):
```bat
setup.bat
```

O manualmente:
```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
playwright install chromium
```

## Instalacion y uso al descargar este repositorio

### Opcion A: Clonar con Git

```bat
git clone https://github.com/<tu-usuario>/actimo-reader.git
cd actimo-reader
setup.bat
```

### Opcion B: Descargar ZIP desde GitHub

1. En GitHub, clic en **Code > Download ZIP**
2. Extrae el ZIP en una carpeta (por ejemplo: `C:\Users\Oscar\source\repos\actimo-reader`)
3. Abre esa carpeta en VS Code
4. En terminal (PowerShell o CMD), ejecuta:

```bat
setup.bat
```

### Primer arranque

1. Edita `config.json` con tu numero y URL de Actimo
2. Ejecuta una corrida manual para autenticar (OTP):
```bat
python main.py
```
3. Para ejecucion diaria:
```bat
python main.py --schedule
```

## Configuracion (config.json)

Edita config.json antes del primer uso:

```json
{
  "phone": "+50212345678",
  "country_code": "+502",
  "actimo_url": "https://disresa.actimo.com",
  "schedule_hour": 8,
  "schedule_minute": 0,
  "headless": true,
  "read_delay_ms": 2500,
  "session_cookies": [],
  "enabled": true
}
```

| Campo            | Descripcion                        | Default |
|------------------|------------------------------------|---------|
| phone            | Numero completo con codigo de pais | ""      |
| country_code     | Prefijo del pais                   | "+502"  |
| actimo_url       | URL base de tu instancia           | "..."   |
| schedule_hour    | Hora de ejecucion diaria (0-23)    | 8       |
| schedule_minute  | Minuto de ejecucion (0-59)         | 0       |
| headless         | Sin ventana de navegador           | true    |
| read_delay_ms    | Pausa entre articulos (ms)         | 2500    |
| session_cookies | Cookies para bootstrap de sesion   | []      |
| enabled          | Activar scheduler                  | true    |

### Reutilizar sesion con cookies

Si Actimo no reconoce sesion solo con `state.json`, puedes definir cookies en `session_cookies`.
El bot intenta en este orden:

1. `session/state.json`
2. `session_cookies` de `config.json`
3. Login completo con OTP

Ejemplo (valores de muestra):

```json
"session_cookies": [
  {
    "name": "_dd_s",
    "value": "<valor>",
    "domain": "disresa.actimo.com",
    "path": "/",
    "secure": true,
    "sameSite": "Lax"
  },
  {
    "name": "actimo-contact-auth",
    "value": "<valor>",
    "domain": "disresa.actimo.com",
    "path": "/",
    "httpOnly": true,
    "secure": true,
    "sameSite": "None"
  }
]
```

Nota: No compartas ni publiques los valores reales de cookies.

## Comandos

| Comando                        | Que hace                                  |
|--------------------------------|-------------------------------------------|
| python main.py                 | Ejecuta el bot UNA vez ahora mismo        |
| python main.py --schedule      | Inicia scheduler diario (Ctrl+C para salir) |
| python main.py --status        | Muestra resultado de la ultima ejecucion  |
| python main.py --clear         | Borra sesion (fuerza re-login)            |

O usa los atajos: run.bat / run_schedule.bat

## Flujo

```
Inicio
  |
  +-- Sesion guardada? --> Si --> Valida? --> Si --> Ir a Noticias
  |                                       --> No --> Login
  +-------------------------> No --> Login
  |
  Login
  |   1. Ingresa numero de telefono
  |   2. Bot hace clic en "Enviame un codigo"
  |   3. Consola muestra: "Ingresa el codigo OTP:"
  |   4. Usuario escribe los 4 digitos + Enter
  |   5. Sesion guardada para proximas ejecuciones
  |
  Noticias
  |   1. Verifica % de engagement
  |   2. Si 100% --> termina sin hacer nada
  |   3. Si <100% --> abre cada articulo "Sin leer",
  |      hace scroll hasta el final, vuelve atras
  |   4. Repite hasta lista vacia
  |
  Fin --> guarda resultado en session/last_run.json
```

## Primer uso (OTP)

La primera vez (o cuando la sesion expire), la consola mostrara:

```
==================================================
  SMS enviado a +50212345678
  Ingresa el codigo de 4 digitos recibido:
==================================================
  Codigo OTP: ____
```

Escribe el codigo y presiona Enter. Las siguientes ejecuciones
NO pediran OTP — la sesion se reutiliza automaticamente.

## Ejecutar como tarea programada de Windows

Para que el bot corra aunque no este la consola abierta:

1. Abre "Programador de tareas" de Windows
2. Crear tarea basica
3. Disparador: Diariamente a la hora que quieras
4. Accion: Iniciar programa
   - Programa: C:\ruta\actimo-reader\.venv\Scripts\python.exe
   - Argumentos: main.py
   - Iniciar en: C:\ruta\actimo-reader
5. En "Condiciones" desmarcar "Solo si el equipo usa corriente alterna"

Nota: El OTP solo se necesita la primera vez o cuando la sesion expire.
Con Task Scheduler, asegurate de haber hecho login manual al menos una vez
para guardar la sesion antes de automatizarlo completamente.
