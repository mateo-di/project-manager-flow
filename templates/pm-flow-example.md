# Plan de ejemplo — reserva de la sala de ensayo (ficticio)

Este archivo es un ejemplo reutilizable para `pm html`. Copialo como `prd.md`, `proposal.md`,
`design.md`, `spec.md` o `workplan.md` y reemplazá el contenido por tu plan real. El bloque
`pm-flow` es opcional: si falta, la página muestra la información faltante como pendiente en
lugar de inventar un flujo. Todo lo declarado acá es ficción para demostrar el contrato.

```pm-flow
{
  "version": "0.2",
  "titulo": "Reserva de la sala de ensayo — plan ficticio",
  "resumen": "Los vecinos pueden reservar la sala de ensayo. Si el horario está ocupado, la comisión evalúa una alternativa mientras la encargada recibe el aviso.",
  "decisiones_pendientes": [
    "Confirmar si la comisión puede responder fuera del horario habitual.",
    "Definir quién avisa a la encargada cuando se libera una sala."
  ],
  "alcance": "Solo reservas de la sala ficticia del centro vecinal de ejemplo.",
  "limites": [
    "Sin pagos ni cobros en línea.",
    "Sin integración con calendarios externos.",
    "No reemplaza la revisión humana de las excepciones."
  ],
  "aprobacion": {
    "estado": "pendiente",
    "detalle": "Pendiente de revisión por la comisión vecinal ficticia."
  },
  "pasos": [
    {
      "id": "P1",
      "titulo": "Recibir solicitud",
      "actor": "Persona vecina",
      "datos": ["Formulario de reserva ficticio", "Horario deseado"],
      "conclusion": "La solicitud queda registrada.",
      "ejemplo": "Una vecina pide la sala el jueves de 18 a 20.",
      "estado": "verificado",
      "aristas": [
        {
          "destino": "P2",
          "tipo": "normal",
          "etiqueta": "cuando el formulario está completo"
        },
        {
          "destino": "P4",
          "tipo": "parallel",
          "etiqueta": "en paralelo, avisar a la encargada de la sala"
        }
      ]
    },
    {
      "id": "P2",
      "titulo": "Verificar disponibilidad",
      "actor": "Encargada de la sala",
      "datos": ["Calendario ficticio de la sala"],
      "conclusion": "El horario está libre o ya está ocupado.",
      "ejemplo": "El jueves está libre; el viernes ya está reservado.",
      "estado": "propuesto",
      "aristas": [
        {
          "destino": "P7",
          "tipo": "normal",
          "etiqueta": "si el horario está libre, confirmar la reserva"
        },
        {
          "destino": "P3",
          "tipo": "exception",
          "etiqueta": "si el horario está ocupado, pedir una alternativa"
        }
      ]
    },
    {
      "id": "P3",
      "titulo": "Resolver excepción",
      "actor": "Comisión vecinal",
      "datos": ["Motivo de la excepción"],
      "conclusion": "La excepción se deriva a la comisión para su respuesta.",
      "ejemplo": "El viernes está ocupado. El taller propone usar la sala el sábado.",
      "estado": "verificado",
      "aristas": [
        {
          "destino": "P5",
          "tipo": "wait",
          "etiqueta": "mientras la comisión vecinal revisa el caso"
        }
      ]
    },
    {
      "id": "P4",
      "titulo": "Avisar a la encargada",
      "actor": "Persona vecina",
      "datos": ["Aviso de solicitud recibida"],
      "conclusion": "La encargada queda enterada de la solicitud.",
      "ejemplo": "La encargada recibe un aviso ficticio por la solicitud del jueves.",
      "estado": "propuesto",
      "aristas": [
        {
          "destino": "P7",
          "tipo": "normal",
          "etiqueta": "adjuntar el aviso al comprobante solo si P2 confirma disponibilidad"
        }
      ]
    },
    {
      "id": "P5",
      "titulo": "Esperar respuesta de la comisión",
      "actor": "Comisión vecinal",
      "datos": ["Respuesta de la comisión"],
      "conclusion": "La comisión aprueba o rechaza la excepción.",
      "ejemplo": "La comisión responde el martes que aprueba la excepción.",
      "estado": "propuesto",
      "aristas": [
        {
          "destino": "P2",
          "tipo": "normal",
          "etiqueta": "si la comisión aprueba la alternativa, verificar el nuevo horario"
        },
        {
          "destino": "P6",
          "tipo": "block",
          "etiqueta": "si la comisión rechaza o no responde, bloquear la reserva"
        }
      ]
    },
    {
      "id": "P6",
      "titulo": "Bloquear reserva",
      "actor": "Encargada de la sala",
      "datos": ["Motivo del bloqueo"],
      "conclusion": "La reserva queda bloqueada y registrada.",
      "ejemplo": "La sala sigue ocupada el jueves y la solicitud queda bloqueada.",
      "estado": "propuesto",
      "aristas": [
        {
          "destino": "P2",
          "tipo": "recovery",
          "etiqueta": "cuando se libera la sala o cambia el horario, reintentar la verificación"
        }
      ]
    },
    {
      "id": "P7",
      "titulo": "Confirmar reserva",
      "actor": "Encargada de la sala",
      "datos": ["Reserva confirmada", "Comprobante ficticio"],
      "conclusion": "La reserva queda confirmada para la persona solicitante.",
      "ejemplo": "Se confirma la sala para el jueves de 18 a 20.",
      "estado": "verificado",
      "aristas": []
    }
  ],
  "trazabilidad": {
    "requisitos": [
      {
        "id": "R1",
        "texto": "Registrar cada solicitud ficticia de la sala.",
        "escenarios": ["S1"],
        "tareas": ["T1"],
        "pruebas": ["X1"],
        "estado": "verificado"
      },
      {
        "id": "R2",
        "texto": "Avisar cuando el horario pedido ya está ocupado.",
        "escenarios": ["S2"],
        "tareas": ["T2"],
        "estado": "propuesto"
      }
    ],
    "escenarios": [
      {
        "id": "S1",
        "texto": "Solicitud con horario libre.",
        "requisitos": ["R1"],
        "tareas": ["T1"],
        "pruebas": ["X1"],
        "estado": "verificado"
      },
      {
        "id": "S2",
        "texto": "Solicitud con horario ocupado.",
        "requisitos": ["R2"],
        "tareas": ["T2"],
        "estado": "propuesto"
      }
    ],
    "tareas": [
      {
        "id": "T1",
        "texto": "Modelar el formulario ficticio de reserva.",
        "requisitos": ["R1"],
        "pruebas": ["X1"],
        "estado": "propuesto"
      },
      {
        "id": "T2",
        "texto": "Redactar el aviso ficticio de horario ocupado.",
        "requisitos": ["R2"],
        "estado": "propuesto"
      }
    ],
    "pruebas": [
      {
        "id": "X1",
        "texto": "Prueba ficticia: registrar una solicitud completa.",
        "escenarios": ["S1"],
        "estado": "propuesto"
      }
    ]
  }
}
```

## Notas para quien edita el ejemplo

- Reemplazá los textos, IDs y estados por los de tu plan. Los estados son `propuesto`,
  `verificado` o `pendiente`; si faltan, la página los muestra como pendientes.
- `decisiones_pendientes` es una lista explícita de decisiones abiertas; se muestra en el resumen.
- Las aristas usan `destino` (un ID de paso), `tipo` y `etiqueta` con la condición o consecuencia
  real de la transición. Los tipos son `normal`, `exception`, `block`, `wait`, `parallel` y
  `recovery`.
- La trazabilidad admite enlaces directos: requisitos a escenarios, tareas y pruebas; escenarios
  a requisitos, tareas y pruebas; tareas a requisitos y pruebas; pruebas a escenarios. Lo que no
  se declara se muestra como pendiente; no se infiere entre variantes.
- Para incluir otros archivos, pasalos explícitamente con `--include`; no se buscan solos.
- Verificá con `pm html plan.md --check` y revisá la página vos mismo antes de compartirla.
