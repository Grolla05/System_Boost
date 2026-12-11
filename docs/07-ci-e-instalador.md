# 07 — CI e instalador

← Anterior: [06 — Testes](06-testes.md) · [Índice](README.md) · Próximo: [08 — Decisões de projeto](08-decisoes-de-projeto.md)

> Como o repositório se verifica sozinho a cada envio e como o instalador do Windows é montado.

---

## 1. GitHub Actions

O arquivo [.github/workflows/ci.yml](../.github/workflows/ci.yml) roda em todo `push` e `pull_request`, com dois jobs em `windows-latest` e Python 3.11.

```mermaid
flowchart LR
    A["push ou pull request"] --> B["job test"]
    A --> C["job build"]
    B --> B1["pip install -r requirements-dev.txt"] --> B2["ruff check ."] --> B3["pytest com cobertura"]
    C --> C1["python build.py"]
```

**Figura 1 — Pipeline de CI**

**Tabela 1 — Jobs**

| Job | Verifica |
| --- | --- |
| `test` | Lint e suíte de testes, com relatório de cobertura de `backend` e `frontend` |
| `build` | Que o `System Boost.exe` é gerado sem erro |

Duas escolhas de segurança valem para o arquivo inteiro: `permissions: contents: read` limita o que o workflow pode fazer, e as actions são fixadas por **SHA do commit**, para que uma tag alterada não mude o que roda. Ao atualizar uma action, troque o SHA e mantenha o comentário com a versão.

O CI roda em `push` e `pull_request` para `main` e `Grolla`. Releases saem do [release.yml](../.github/workflows/release.yml) (seção 4) e as dependências são atualizadas pelo [Dependabot](../.github/dependabot.yml) (seção 5).

## 2. O instalador em Inno Setup

O [installer.iss](../installer.iss) descreve o instalador. A Tabela 2 reúne as decisões principais.

**Tabela 2 — Comportamento do instalador**

| Item | Valor | Motivo |
| --- | --- | --- |
| `PrivilegesRequired` | `admin` | O exe sempre exige elevação; instalar por máquina é coerente |
| `DefaultDirName` | `{autopf}\System Boost` | `Program Files` |
| Idiomas | Português do Brasil e inglês | Público principal |
| Atalhos | Menu Iniciar e área de trabalho | Criados sempre |
| Pós-instalação | Abre o programa pelo atalho | Ver a seção 3 |
| Cópia antiga | Remove `{localappdata}\Programs\System Boost` | Versões até 0.1.0 instalavam por usuário |
| Desinstalação | Oferece `undo --all` antes de remover | Depois de remover, ninguém mais restaura os valores |

## 3. Por que abrir pelo atalho

As entradas `postinstall` do Inno Setup rodam como o usuário original, sem elevação. Como o exe exige Administrador, um `CreateProcess` direto falharia com o erro 740. Abrir pelo atalho com `shellexec` dispara o UAC normalmente.

## 4. Release e atualização automática

O fluxo é o mesmo do J.A.R.V.I.S. Cada merge na `main` dispara o [release.yml](../.github/workflows/release.yml):

```mermaid
flowchart LR
    A["merge na main"] --> B["ruff + pytest"] --> C["próxima versão<br/>(VERSION + tags)"] --> D["python installer.py"]
    D --> E["release/test_setup.ps1"] --> F["release/sign_release.py<br/>(.minisig)"] --> G["Release vX.Y.Z"] --> H["VERSION de volta<br/>na main e na Grolla"]
```

**Figura 2 — Pipeline de release**

- **Versão.** `VERSION` define major.minor; o patch sobe sozinho a partir da última tag `vX.Y.*`. Para subir minor/major, edite `VERSION` para `X.Y.0` no PR.
- **Assets.** `SystemBoost-Setup.exe` e `SystemBoost-Setup.exe.minisig`. O GitHub publica o SHA-256 de cada asset (`digest`).
- **Ensaio.** `workflow_dispatch` em outra branch gera, testa e assina o setup, guarda como artifact de 7 dias e não cria tag nem Release.
- **Segredo.** O environment `release` guarda `MINISIGN_SECRET_KEY`. Sem ele a assinatura falha e nenhum Release sai.

No app instalado, [backend/updater.py](../backend/updater.py) consulta o último Release ao abrir o menu (cache de 6 h). Com versão nova, a tela **ATUALIZAÇÃO DISPONÍVEL!!** pergunta: Enter baixa o setup, confere tamanho, SHA-256 e a assinatura Minisign contra a `PUBLIC_KEY` embutida, roda `SystemBoost-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /UPDATE` e fecha o app. O setup espera o exe liberar, substitui na mesma pasta (AppId fixo) e reabre o app, que avisa "Atualizado para a versão X". Esc adia aquela versão por 24 h. Em modo dev (`python main.py` ou `dist/`) nada acontece.

**Configuração inicial (uma vez):**

1. `python release/sign_release.py --generate C:\fora\do\repo\systemboost-release.key` e cole a chave pública em `PUBLIC_KEY` de `backend/updater.py`.
2. Crie o environment `release` (Settings → Environments) e o secret: `gh secret set MINISIGN_SECRET_KEY --env release < C:\fora\do\repo\systemboost-release.key`.
3. Em Settings → Actions → General, dê permissão de escrita ao `GITHUB_TOKEN`.

## 5. Dependabot

[.github/dependabot.yml](../.github/dependabot.yml) abre PRs contra a `Grolla`: pip semanal (minor e patch agrupados, majors em PR própria) e GitHub Actions mensal (todas agrupadas; troca SHA e comentário `# vN` juntos).

---

← Anterior: [06 — Testes](06-testes.md) · [Índice](README.md) · Próximo: [08 — Decisões de projeto](08-decisoes-de-projeto.md)
