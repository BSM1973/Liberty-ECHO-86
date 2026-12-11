# LIBERTY RELEASE CENTER — un seul atelier de distribution

Ce système est hébergé dans **BSM1973/Liberty-ECHO-86**, car c'est là que
les six secrets de signature et de notarisation Apple ont déjà fonctionné.
Il n'est donc pas nécessaire de les copier dans chaque dépôt Liberty.

## Une manipulation pour publier

1. GitHub → dépôt **Liberty-ECHO-86** → **Actions**.
2. Choisir **LIBERTY RELEASE CENTER**, puis **Run workflow**.
3. Sélectionner `pedal-legends`, `echo-86` ou `organix`.
4. Laisser le champ Version vide pour la version enregistrée.
5. Cliquer sur **Run workflow**. Les compilations macOS et Windows démarrent.

À la fin :
- `LIBERTY-<plugin>-macOS-SIGNED-NOTARIZED` contient le `.pkg` universel
  AU et VST3 **signé Developer ID**, **notarisé Apple** et avec ticket agrafé.
- `LIBERTY-<plugin>-Windows-x64-EXE-UNSIGNED` contient le programme
  d'installation VST3 Inno Setup, avec désinstallateur Windows. Le fichier
  est **non signé Authenticode** (à signer séparément pour une distribution
  professionnelle sans avertissement SmartScreen).

Une notarisation Apple rejetée fait échouer le travail ; aucun paquet ne
porte le nom « SIGNED-NOTARIZED » sans réception du statut **Accepted** et
validation des commandes `stapler`, `spctl` et `pkgutil`.

## Préenregistrés

- PEDAL LEGENDS → dépôt `BSM1973/Liberty-Pedal-Legends`, version 0.6.1,
  80 pédales et 400 presets, AU/VST3 Mac et VST3 Windows.
- ECHO 86 → dépôt `BSM1973/Liberty-ECHO-86`, version 0.1.0,
  AU/VST3 Mac et VST3 + Standalone Windows.
- ORGANIX → dépôt `BSM1973/Liberty-Organix`, version 1.3.5,
  AU/VST3 macOS universel (Apple Silicon + Intel), MIDI Learn. Le Release Center
  compile et notarie ORGANIX **avec les secrets déjà fonctionnels d'ECHO 86**.
  Pour ORGANIX, la chaîne Windows 64 bits compile et teste le VST3,
  puis produit un installateur Inno Setup EXE. Le téléchargement est
  automatiquement contrôlé par SHA256.

## Les 20 prochains plugins

Ajouter une entrée dans `ReleaseCenter/catalog.json`, avec les champs
`repository`, `product_name`, `cmake_source`, `target`, `version`,
`juce_checkout` et `standalone`, puis ajouter son identifiant à la liste
`options` de l'input `plugin` dans le workflow. **Pas de certificats
supplémentaires ni de secrets par dépôt.**

La compilation nécessite actuellement des dépôts publics GitHub
`BSM1973/*`, sous `main` et basés sur JUCE + CMake. D'autres structures
de plugin nécessiteront un profil de build spécifique.

## Sécurité et limites

Les certificats et le mot de passe Apple restent dans les secrets du dépôt
ECHO 86 et ne doivent jamais être publiés ou envoyés par message.
La compilation des sources externes est faite **sans secrets Apple**, puis
les binaires compilés sont transférés dans un job macOS distinct qui signe
et notarie. Ne jamais utiliser ce système pour signer du code non fiable.

Les packages restent à **installer et tester dans Ableton Live, Logic et
autres DAW** avant livraison commerciale. Le packaging ne valide pas, à lui
seul, le comportement audio du plugin ou toutes les configurations système.

## ORGANIX : automatisation sans recopie des secrets

Lors de l'intégration initiale d'ORGANIX, une modification vérifiée du catalogue
sur `main` déclenche directement le Release Center pour **ORGANIX**.
Le build, la signature, la soumission Apple et le `.pkg` sont réalisés
dans la même chaîne, sans configurer de secrets dans le dépôt ORGANIX.
Le succès est conditionné à `notarytool: Accepted`, `stapler`, Gatekeeper
et vérification des signatures. Si une étape échoue, il n'y a pas d'Artifact
commercial `SIGNED-NOTARIZED`.

Pour les versions suivantes, l'entrée `organix` est sélectionnable dans
le même menu central. Aucun fichier de certificats ou mot de passe ne doit
être ajouté au dépôt ni envoyé dans la conversation.

## ORGANIX Windows 64 bits

En sélectionnant `organix` dans le Release Center, le même lancement construit
désormais **deux livrables** :

- macOS : `LIBERTY-organix-macOS-SIGNED-NOTARIZED`, PKG universel AU+VST3,
  signé avec les certificats Apple déjà présents dans le centre.
- Windows : `LIBERTY-organix-Windows-x64-EXE-UNSIGNED`, installateur Inno Setup
  pour VST3 64 bits avec désinstalleur. Le job compile les tests et effectue une
  vérification du fichier EXE publié avec SHA256 après téléchargement.

L'installateur Windows **n'a pas de signature Authenticode** : Windows peut
afficher un avertissement SmartScreen. Les vérifications de compilation et de
packaging ne remplacent pas un essai réel dans un DAW sur Windows.

## MAGNETO LEGENDS — v0.3.4

Registered for the universal AU/VST3 signed and notarized PKG and Windows x64 VST3 EXE (unsigned Authenticode). This release is pinned to source c07fa313c1969c9f5c0c85b46e34eb067aba61a1. The selection job checks the exact three successful qualification runs before compilation/signing. A commit message containing `[release magneto-legends]` triggers this product on push; other existing push selections remain ORGANIX. Manual selection is also available. No Apple secrets are copied. Source deployment minimum macOS 12.0. Actual DAW listening and realtime host qualification remain open.

### Direct validated-binary release (MAGNETO LEGENDS)
The macOS build has already succeeded in the product repository. For subsequent Release Center runs, import its exact approved distribution artifact 16513031329, verify the run, SHA-256, source commit, version, architecture and local signatures, and sign in one macOS job using the existing trusted signing script. No source compilation or plugin execution with Apple secrets. The package is verified after download. A `[release-center-maintenance]` commit skips release work, preventing accidental duplicate notarization. Existing runs retain their original workflow. To update the frozen version, update the source SHA, CI run IDs, artifact ID and download inputs together.

## RÈGLE PERMANENTE — tous les plugins Liberty : zéro recompilation pour notarisation

Le workflow central n'a plus de job de compilation macOS. Il importe exclusivement des artefacts qualifiés, avec SHA source exact, run vert et ID d'artefact. MAGNETO LEGENDS dispose de son adaptateur ; les autres entrées historiques sont bloquées tant que leurs artefacts et adaptateurs ne sont pas enregistrés. Aucun fallback de compilation. Windows est une option explicite désactivée par défaut, ne jamais la cocher si un EXE qualifié existe déjà. Toute nouvelle intégration doit appliquer ce contrat. Les workflows de développement restent séparés. Les anciens workflows spécifiques de notarisation avec compilation ne doivent pas être relancés pour un binaire déjà validé. Une modification de maintenance ne déclenche pas de notarisation. Les certificats restent inchangés.
