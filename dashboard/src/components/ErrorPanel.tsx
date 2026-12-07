/** Message d'erreur de données nommant le fichier en cause (spec F09 — R3). */
import { DataError } from "../data/loader";

/** `title` : par défaut, la page entière est en cause ; une section précise le sien (P7). */
export function ErrorPanel({ error, title = "Impossible d'afficher cette page." }: { error: Error; title?: string }) {
  const detail = error instanceof DataError ? error.message : `Erreur d'affichage : ${error.message}`;
  return (
    <div class="error-panel" role="alert">
      <p class="error-panel__title">{title}</p>
      <p>{detail}</p>
    </div>
  );
}
