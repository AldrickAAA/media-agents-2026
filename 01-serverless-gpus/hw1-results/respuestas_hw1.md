# Respuestas listas para Homework 1 · Module 1: Make it work

> **Formulario oficial:** https://courses.datatalks.club/production-ai-agents-generative-media/homework/module1
> **Fecha de corrida (UTC):** `2026-12-06T23:25:56Z` · **Región:** `eu-north1`

---

### Pregunta 1
**What is the creative idea behind your asset? Why did you choose this topic? Two or three sentences.**

```text
I am building a multi-brand marketing media factory that turns structured product briefs into clean studio visuals for social media carousels and short video keyframes. I chose 10 everyday consumer product scenes without text or people so I can reuse the same asset set for layout composition and Homework 3 batch scaling.
```

### Pregunta 2
**Which model did you use?**

```text
Efficient-Large-Model/Sana_1600M_1024px_diffusers
```

### Pregunta 3
**Which modality?**

- Seleccionar: **`Image`**

### Pregunta 4
**How did you run it?**

- Seleccionar: **`Endpoint`**

### Pregunta 5
**Which GPU did you run on?**

- Seleccionar: **`L40S`**

### Pregunta 6
**What was your median generation time per media asset, in seconds?**

```text
1.93
```

### Pregunta 7
**What is your projected cost per asset at N = 1000, in USD?**

```text
0.000476
```

---

## Desglose técnico y económico completo (Lección 1.5)

- **Startup manual (`PROVISIONING -> RUNNING`):** `129.00 s`
- **Carga del modelo usada en `F` (`load_s`):** `49.80 s` *(espera medida en script: `0.19 s`)*
- **Tarifa GPU usada:** `$0.8100/h` (`L40S` en `eu-north1`)
- **Coste fijo por corrida (`F`):** `$0.040230`
- **Coste marginal por activo (`c`):** `$0.000435`
- **Coste proyectado en `N = 10`:** `$0.004458/imagen`
- **Coste proyectado en `N = 1000`:** `$0.000476/imagen`
- **Punto de equilibrio (*breakeven*) frente a API `$0.03`/llamada:** `2 activos`

---

## Borrador opcional para Learning in Public (LinkedIn / X)

```text
Completed Module 1 of Production AI Agents for Generative Media!

I ran Efficient-Large-Model/Sana_1600M_1024px_diffusers on Nebius Serverless AI (L40S preemptible Endpoint) and generated 10 multi-brand studio product assets in one run (grid attached).
It takes 1.93 s to generate one asset (median of 10).
At 1000 assets, one costs about $0.00048.

The idea: I am building a multi-brand marketing media factory that turns structured product briefs into clean studio visuals for social media carousels and short video keyframes. I chose 10 everyday consumer product scenes without text or people so I can reuse the same asset set for layout composition and Homework 3 batch scaling.

@DataTalksClub @Nebius
```
