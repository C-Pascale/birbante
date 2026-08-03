"""
Applica il Fix 3: fallback all'API feed quando non ci sono carousel categories.
Robusto a differenze di spazi/indentazione tra versioni.
Esegui da /opt/vibravid-app con: python3 apply_fix3.py
"""
import sys
import os

TARGET = os.path.join("VibraVid", "services", "mediasetinfinity", "scrapper.py")

if not os.path.exists(TARGET):
    print(f"ERRORE: file non trovato: {TARGET}")
    sys.exit(1)

with open(TARGET, "r", encoding="utf-8") as f:
    lines = f.readlines()

# Controlla se fix già applicato
if any("No carousel categories" in l or "direct feed API fallback" in l for l in lines):
    print("Fix 3 già applicato.")
    sys.exit(0)

# Strategia: trova la riga "existing_ids.add(ep.id)" dentro collect_season,
# poi trova la fine del blocco "if 'categories' in season:" e inserisce l'else.

ELSE_LINES = [
    "                else:\n",
    "                    # No carousel categories found on the season page (HTML structure\n",
    "                    # changed or page redirected). Fall back to the programs feed API\n",
    "                    # directly — no HTML scraping required.\n",
    "                    print(f\"No carousel categories for season {season['tvSeasonNumber']}, using direct feed API fallback...\")\n",
    "                    episodes = self._get_all_season_episodes(season)\n",
    "                    season['episodes'] = episodes\n",
    "                    print(f\"Feed API fallback: {len(episodes)} episodes for season {season['tvSeasonNumber']}\")\n",
]

# Trova la riga "existing_ids.add(ep.id)" e nota il suo indice
target_idx = None
for i, line in enumerate(lines):
    if "existing_ids.add(ep.id)" in line and "ep.id not in existing_ids" not in line:
        target_idx = i
        break

if target_idx is None:
    print("ERRORE: riga 'existing_ids.add(ep.id)' non trovata.")
    sys.exit(1)

# Dalla riga trovata, vai avanti finché l'indentazione scende a 16 spazi
# (livello del "if 'categories' in season:") o troviamo "# Step 8"
insert_idx = target_idx + 1
while insert_idx < len(lines):
    stripped = lines[insert_idx].rstrip()
    if stripped == "":
        insert_idx += 1
        continue
    # calcola l'indentazione
    indent = len(lines[insert_idx]) - len(lines[insert_idx].lstrip())
    if indent <= 16 or "# Step 8" in lines[insert_idx]:
        break
    insert_idx += 1

# Inserisci il blocco else
new_lines = lines[:insert_idx] + ELSE_LINES + lines[insert_idx:]

with open(TARGET, "w", encoding="utf-8") as f:
    f.writelines(new_lines)

print(f"✓ Fix 3 applicato in {TARGET}")
print("  Fallback diretto all'API feed per stagioni senza carousel HTML.")
