# 04 — Checklist Técnico de Produção, Deploy em VPS e Prontidão para Piloto

> **Quando usar:** Ao tirar o ClarIA do `ngrok` local e subir em servidor fixo (VPS) para apresentações profissionais e pilotos escolares.

---

## 1. VPS Recomendada
- **Fase 1 (Demos + 1 Turma Piloto / até 30 alunos):** 4 vCPU, 8 GB RAM, 80 GB SSD (Ubuntu 24.04) — Hetzner / Hostinger KVM / Contabo / DigitalOcean — **R$ 70 a R$ 160/mês**.
- **Fase 2 (3–5 Escolas / 150–300 alunos):** 8 vCPU, 16 GB RAM (ou 4 vCPU + STT nuvem) + PostgreSQL gerenciado — **R$ 180 a R$ 380/mês**.
- *Por que 8 GB RAM já na Fase 1:* folga segura para `faster-whisper` (`base` int8) + FastAPI sem risco de OOM.

---

## 2. Checklist de Infraestrutura e Deploy
- [ ] Registrar domínio próprio e apontar DNS `A` (`api.seudominio.com.br` -> IP da VPS).
- [ ] Subir **Caddy** (TLS Let's Encrypt automático) ou **Nginx + Certbot** na porta 443 fazendo proxy para FastAPI (`127.0.0.1:8080`).
- [ ] Ativar firewall UFW liberando apenas `22` (SSH por chave), `80` e `443`.
- [ ] Configurar `docker-compose.yml` com `restart: unless-stopped` e **2 volumes persistentes**: `./data/db` e `./data/audio_cache` (preservando o cache da ElevenLabs entre deploys!).
- [ ] Ajustar `.env` de produção: `APP_ENV=production`, `USE_MOCK_AI=false`, `CORS_ORIGINS` restrito, limites de gasto configurados no Gemini/ElevenLabs e senhas de demo protegidas/removidas.
- [ ] Backup diário automático do banco (`cron` -> nuvem externa).
- [ ] Atualizar `eas.json` para a URL fixa HTTPS (sem `ngrok`), habilitando `downloadFirst: true` nativo, e gerar APK assinado.
- [ ] Configurar monitoramento gratuito (UptimeRobot / Better Stack) pingando `/health` a cada 5 min com alerta.

---

## 3. Ordem Recomendada das Evoluções Técnicas (Pós-Apresentação -> Piloto)
1. **Segurança `/api/v1/agent/*`:** token de sessão do tablet (`X-Tablet-Token`) + rate-limit + teto diário de caracteres TTS.
2. **Persistência de Progresso:** tabela `student_activity_progress` para o aluno continuar de onde parou ao trocar de tablet compartilhado.
3. **Aba de Acompanhamento Pedagógico:** endpoint agregador de progresso + telemetria MAPE-K exibido na tela do professor + exportação PDF/CSV.
4. **Alembic + Multi-Escola (`school_id`):** isolamento real entre escolas e migrações versionadas de banco.
5. **Teste de Carga de Voz (15–20 simultâneos):** avaliar se CPU aguenta ou plugar adapter de STT em nuvem (Groq Whisper / Scribe).
6. **Contingência de Wi-Fi:** levar roteador 4G/5G próprio nas visitas e primeiras aulas do piloto (~R$ 50/mês).
