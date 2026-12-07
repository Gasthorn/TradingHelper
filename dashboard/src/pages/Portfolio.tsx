/**
 * `#/portfolio/:id` (spec F09 — R20) : equity, répartition, journal des trades. Un `id` absent de
 * `manifest.strategies` (comparaison exacte) affiche « Page introuvable » (R1).
 */
import type { ManifestFile } from "../types/export_manifest";
import { NotFound } from "./NotFound";

export function Portfolio({ manifest, id }: { manifest: ManifestFile; id: string }) {
  const strategy = manifest.strategies.find((s) => s.id === id);
  if (strategy === undefined) return <NotFound />;
  return (
    <section>
      <h1>Portefeuille {strategy.id}</h1>
    </section>
  );
}
