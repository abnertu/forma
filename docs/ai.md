# Local AI

Forma serves declared GGUF models through pinned native llama.cpp and llama-swap. Nix generates routing, Caddy and systemd policy. Before it changes a service, the Arch adapter validates prepared artifacts, ownership and service readiness. Binaries and models stay at declared native paths outside the store.

```text
Tailnet HTTPS → Tailscale Serve → loopback Caddy → loopback llama-swap → loopback llama-server
```

Caddy exposes only `/health` and `/v1/*` through the tailnet route. The AI module declares model identities, profiles, runtime versions and checksums.

## Selecting models

`programs.ai.llama.model.name` selects the default. An empty `llama.models` uses single-model mode. An explicit selection must enable each referenced model, also the default:

```nix
programs.ai.llama = {
  model = {
    name = "qwen3.5-4b-q4-k-m";
    device = "Vulkan0";
  };
  concurrentModels = true;
  maxLoadedModels = 2;
  memoryBudgetMiB = 10240;
  models = {
    "qwen3.5-4b-q4-k-m" = {
      enable = true;
      contextSize = 16384;
      fit = false;
      gpuLayers = 99;
      vramEstimateMiB = 6144;
    };
    "qwen2.5-coder-3b-q4-k-m" = {
      enable = true;
      contextSize = 4096;
      vramEstimateMiB = 3072;
    };
  };
};
```

- Declare the device for your machine. Each model controls device, context, cache, batch, slots and offload. Per-model settings override `llama.model` settings for the default model.
- `mtpDraftTokens` drafts tokens with the multi-token prediction layers of a model file. The default of 0 turns drafting off.
- `threads` and `threadsBatch` set generation and prompt-processing CPU threads. Unset values inherit the inventory value of the model.
- Backends use Jinja templates and disable context shifting.
- Profiles share a backend process and change sampling and thinking only.
- The target model supplies each profile's defaults. Explicit profile fields override those defaults individually.
- `enableThinking` controls new reasoning. `preserveThinking` retains earlier reasoning where the model template supports it.
- These controls are independent. The managed Qwen3.5 template does not support earlier-turn preservation.
- Evaluation rejects unknown fields, unselected profile targets, invalid batches and unsupported reasoning preservation.
- Concurrent selection cannot exceed `maxLoadedModels`. Backends load on demand and stay resident. Without concurrency, the limit is 1, and models swap on demand.
- `idleUnloadSeconds` stops a backend after that idle time and frees its memory. The next request loads the model again. The default of 0 keeps the backend.
- `hostCacheMiB` keeps processed prompts of other conversations in host memory. The default of 0 turns this cache off.
- Preparation covers the selection. Deselection removes no artifacts.

`memoryBudgetMiB` needs a `vramEstimateMiB` for each selected model.
Concurrent models use the sum of their estimates.
Exclusive models use the largest estimate because they swap on demand.
These are planning estimates, not allocation limits.
Fixed offload, context and batch with `fit = false` prevent fitting that depends on load order.
Measure peak prompt processing with headroom for the desktop and Sunshine.
After runtime or model changes, measure again.

Set `vramLimitsMiB` to enforce kernel limits for the router and all its backends:

```nix
programs.ai.llama.vramLimitsMiB = {
  "drm/0000:03:00.0/vram" = 10239;
  "drm/0000:12:00.0/vram" = 1;
};
```

Use the region names reported by your driver.
This example divides a total 10 GiB budget between two GPU regions.
The startup guard enables `dmem` in the service's ancestors and verifies each `dmem.max` limit before starting inference.
A missing controller, missing region, existing allocation, or failed readback prevents startup.
The limits cover all aliases and backend children together.
The desktop stays outside the service cgroup.
Drivers can move allocations to host memory when VRAM is exhausted.
Qualify fixed offload and context settings separately to avoid that slowdown.

### Declaring a model

Declare a GGUF model that the inventory does not hold. Then select it by its name:

```nix
programs.ai.llama = {
  artifacts.my-model = {
    id = "My-Model:Q4";
    repository = "example/My-Model-GGUF";
    revision = "0123456789abcdef0123456789abcdef01234567";
    files = {
      "Q4/My-Model-00001-of-00002.gguf" = "<SHA-256>";
      "Q4/My-Model-00002-of-00002.gguf" = "<SHA-256>";
    };
  };
  model = {
    name = "my-model";
    device = "Vulkan0";
  };
};
```

- `files` lists each GGUF file with its path in the repository. llama.cpp loads the first name, unless `file` names another one.
- Preparation stores the files in `/var/lib/llama/models/my-model/`.
- Runtime and sampling settings start from the common defaults. Set them in `llama.model` or `llama.models.my-model`.
- A declared name must differ from each inventory name. The model IDs and their profile aliases must be unique.

### The default model

The default is `qwen4-35b-a3b-ud-iq2-s`, a 2-bit quant of Qwen4 35B A3B.

- It needs a GPU with 16 GiB. Its defaults use about 13.8 GiB of device memory, with all layers on the GPU.
- Its second file is an 11 GiB lookup table. llama.cpp reads the table from disk on demand, so keep the models on an SSD.
- The defaults use a 48K context, microbatch 256 and eight CPU threads.
- `mtpDraftTokens = 2` drafts tokens with the prediction layers of the model file. Set 0 to save about 0.6 GiB. The value works only for a model file that has these layers.
- The default alias uses the general-thinking recipe.

Measure these fixed settings on your hardware before deployment.
Query `/v1/models` for exact API IDs.

## Agent tools

With `programs.ai.enable`, the AI module installs these AUR packages, each with its own switch:

| Package | Option |
| --- | --- |
| Claude Code (`claude-code`) | [`programs.ai.claude.enable`](reference/options.md#programsaiclaudeenable) |
| Claude Desktop (`claude-desktop`, only with the desktop) | [`programs.ai.claudeDesktop.enable`](reference/options.md#programsaiclaudedesktopenable) |
| Codex (`openai-codex-bin`) | [`programs.ai.codex.enable`](reference/options.md#programsaicodexenable) |

Install newly declared native tools with `forma upgrade system`.

## Agent skills

Forma supplies these built-in skill bundles from locked sources:

| Bundle | Source |
| --- | --- |
| `mattpocock` | `mattpocock/skills` |
| `obsidian` | `kepano/obsidian-skills` |
| `vercel` | `vercel-labs/skills` (`find-skills`) |
| `abnertu` | `abnertu/skills` |
| `gh` | Packaged GitHub CLI source (`gh` and `gh-skill`) |

Each bundle contains an explicit selection; upstream additions are not selected automatically.
The development profile installs `gh`.
Skills require no llama.cpp preparation or activation downloads.

`programs.ai.enable` and `programs.ai.skills.enable` control all managed skills.
Home Manager projects the same selection into these targets:

| Target | Additional switches |
| --- | --- |
| `~/.agents/skills` | `programs.ai.skills.agents.enable` |
| `~/.claude/skills` | `programs.ai.claude.enable` and `programs.ai.skills.claude.enable` |

Setting `programs.ai.skills.enable = false` preserves other AI configuration, including the local Codex profile.
Choose one installation source for each skill.
Otherwise, managed links and marketplace plugins discover it twice.

Disable a bundle or exclude individual skills:

```nix
programs.ai.skills = {
  builtins.obsidian.enable = false;
  exclude = [ "loop-me" ];
};
```

Each bundle uses `programs.ai.skills.builtins.<bundle>.enable`.
Exclusions apply to both targets and include custom sets.
Unmatched exclusion names are ignored, including names from disabled bundles.

Declare additional sets in the machine flake:

```nix
{
  inputs.forma.url = "github:abnertu/forma";
  inputs.personal-skills = {
    url = "github:your-org/your-skills";
    flake = false;
  };

  outputs =
    { forma, personal-skills, ... }:
    forma.lib.mkFlake {
      modules = [
        ./configuration.nix
        {
          programs.ai.skills.sets.personal = {
            source = personal-skills;
            skills.my-skill = "skills/my-skill";
          };
        }
      ];
    };
}
```

Set `programs.ai.skills.sets.<set>.enable = false` to disable one.
Only selected skill directories need a `SKILL.md` file.
Disabled sets and excluded skills do not resolve their directories.
Each enabled set owns its key, and each skill name belongs to one enabled set.
Evaluation rejects ownership conflicts before applying exclusions.

Restored defaults can conflict with custom sets from earlier Forma versions.
Remove redundant custom sets and their machine-owned source inputs.
Alternatively, disable the corresponding built-in bundles before retaining custom replacements.
Conflicts include equal set keys and duplicate skill names under different keys.
Exclusions do not resolve these conflicts.

Review upstream changes before updating sources.
Update Forma's built-in sources in the Forma checkout:

```bash
nix flake update matt-pocock-skills obsidian-skills vercel-skills abnertu-skills
```

Machine flakes adopt those versions through their locked Forma input.
Update machine-owned custom sources in the machine flake:

```bash
nix flake update personal-skills
forma plan
```

Review and commit lock changes before deployment.
Revert the lock change to restore earlier sources.
`forma upgrade system` does not advance skill inputs.
Managed links are read-only and use no Skills CLI lockfile.
Do not run a skill updater against managed links.

### Develop the abnertu skills in place

To edit the `abnertu` skills without a deployment, set a local checkout of `abnertu/skills`:

```nix
users.users.alice.development.skillsPath = "/home/alice/src/skills";
```

- Each selected skill of the `abnertu` bundle links to its directory in the checkout, in `~/.agents/skills` and `~/.claude/skills`. Other bundles keep their locked sources.
- An edit in the checkout takes effect at once.
- Activation stops when a linked skill has no `SKILL.md` in the checkout.
- A new or renamed skill still needs an inventory entry and a lock update in Forma.
- These links are the exception to the updater rule above. An updater writes into the checkout. Review and commit its changes there.
- The option links nothing when AI, skills or the `abnertu` bundle is off.
- It links no excluded skill.
- It links nothing when a custom set replaces the bundle.

Set it to `null` to restore the locked source.

## Codex local profile

When AI, Codex and llama.cpp are enabled, Home Manager generates `~/.codex/llama-cpp.config.toml`. It uses the default model identity and context:

- Provider `llama_cpp` (Responses API at `http://127.0.0.1:11434/v1`), with web search off.
- Auto-compaction at 75% of the selected context.
- Codex multi-agent tools off. The pinned llama.cpp Responses bridge supports only function tools.

From the default Codex home, select the generated profile with `codex --profile llama-cpp`. Home Manager does not project the managed profile into a custom `CODEX_HOME`. To disable it, set `programs.ai.codex.localProfile.enable = false`. Other Codex preferences and credentials stay unmanaged.

The managed Qwen3.5 template preserves multiple system/developer messages in order. The bundled GGUF template rejects that input with HTTP 500 (`System message must be at the beginning`). A client can show a generic overload message.

## FIM completion

For fill-in-the-middle completion, send raw prefix/suffix tokens to `/v1/completions`:

```bash
curl --fail http://127.0.0.1:11434/v1/completions \
  -H 'Content-Type: application/json' \
  --data '{"model":"Qwen2.5-Coder-3B-Q4_K_M.gguf","prompt":"<|fim_prefix|>def add(a, b):\n    <|fim_suffix|>\n\nassert add(2, 3) == 5\n<|fim_middle|>","max_tokens":64,"temperature":0,"stop":["<|fim_pad|>","<|endoftext|>","<|im_end|>"]}'
```

Specify stop tokens for the selected model. When the prefix is ambiguous, add a language or filename hint, such as `# Nix expression`.

## Benchmarks

[The benchmark record](ai-benchmarks.md) holds the measured results of the default model and of earlier experiments. Forma ships no benchmark tool.

## Preparation

```bash
forma ai prepare          # build and verify every declared artifact
forma ai prepare build    # only the pinned llama.cpp
forma ai prepare model    # only download and verify the declared models
```

- `build` builds the declared runtime and patches with native C++, ROCm and Vulkan tools. It installs them into a versioned directory and selects that directory with one rename of the `current` link.
- `model` stages models by identity. It verifies the SHA-256 checksum, then moves the file into place with one rename and records a root-owned receipt.
- Routine deployment compares that identity and metadata. It does not hash the GGUF again.
- Resolve an unknown staging state, a selector mismatch or a checksum mismatch manually.
- Downloads use `hf download --local-dir`. To resume matching staged downloads, run `forma ai prepare model` again. It verifies them before publication.

## Deploying and checking

```bash
forma switch
curl --fail http://127.0.0.1:11434/v1/models
curl --fail http://127.0.0.1:11435/v1/models
sudo tailscale serve status --json
systemctl status llama-swap.service caddy.service
```

Before a build selector exists, deployment reports AI as unprepared and does not touch it. Each extension that requires AI is skipped too.

After preparation, these conditions stop a deployment:

- A missing or changed build or model, or an invalid receipt.
- A Caddyfile that is not empty and that neither Forma nor the `caddy` package wrote.
- Another Tailscale Serve configuration.
- A service that fails or that does not answer.

Forma owns `llama-swap.service` and, while the proxy is on, `caddy.service`. To change Caddy, declare a drop-in for `caddy.service`.

### Withdrawal

When you disable AI, or only its proxy, the next deployment withdraws what Forma set:

- The Tailscale Serve route and the Caddy site go away.
- The Caddyfile returns to its content before Forma.
- Caddy stops when Forma started it.
- Without AI, llama-swap stops, and its unit and configuration go away.

Uninstall withdraws the same way. Prepared binaries, models and their receipts stay.

The receipt `/var/lib/nix-config/arch/receipts/group-ai.json` records these resources. To leave one unmanaged, run `forma forget` with its record:

```bash
forma forget ai:file:caddy/Caddyfile
forma forget ai:unit:caddy.service
forma forget ai:serve:443
```
