# ARRANGIA — installateurs de la version 0.3.1

Cette procédure du **Liberty Release Center** importe les binaires déjà validés
de `BSM1973/Liberty-Arrangia`. Elle ne compile ni le plugin, ni JUCE, ni son
interface. Les certificats restent dans les secrets du dépôt du Release Center.

## Source figée

- Commit produit : `846e8f6d4236aecce0b91d1e887bd2de941a07ca`.
- [Compilation native et qualification, passe 6](https://github.com/BSM1973/Liberty-Arrangia/actions/runs/49280816732).
- [Qualification de l’interface, passe 10](https://github.com/BSM1973/Liberty-Arrangia/actions/runs/49280817058).
- Artefact macOS universel : `16748941553`.
- Artefact Windows x64 : `16749151487`.

`approved-build.json` conserve les identifiants, les noms et les SHA256 des
archives approuvées. L’import contrôle les runs réussis, leur dépôt, leur commit,
leur branche et le workflow attendu, puis les métadonnées des artefacts et les
octets téléchargés. Un artefact expiré, absent ou différent arrête la procédure.
Il n’existe aucun choix automatique du « dernier build » ni fallback de compilation.

## Livrables

| Système | Fichier | Contenu |
|---|---|---|
| macOS 11+, Intel et Apple Silicon | `LIBERTY-arrangia-macOS-Universal-v0.3.1-SIGNED-NOTARIZED.pkg` | AU, VST3 et application autonome, formats sélectionnables |
| Windows 10/11, x64 | `LIBERTY-arrangia-Windows-x64-v0.3.1-UNSIGNED.exe` | VST3 et application autonome, désinstallateur Windows |

Les noms ci-dessus désignent les sorties attendues. Seuls les artefacts d’un
workflow réussi constituent les livrables qualifiés. Le nom `SIGNED-NOTARIZED`
n’est attribué qu’après **Apple Accepted**, agrafage et validation du ticket,
contrôle de la signature du PKG et acceptation de Gatekeeper.

Le PKG installe les formats sélectionnés dans :

- `/Library/Audio/Plug-Ins/Components/ARRANGIA.component` ;
- `/Library/Audio/Plug-Ins/VST3/ARRANGIA.vst3` ;
- `/Applications/ARRANGIA.app`.

Les identifiants des reçus sont distincts et la relocalisation des bundles est
désactivée. Le script de validation installe d’abord un PKG de contrôle sur le
runner jetable, sans secrets Apple, et compare son contenu aux fichiers approuvés.

Sur Windows, le bundle VST3 complet est installé dans le dossier VST3 commun
64 bits ; l’application et le désinstallateur disposent de leur propre dossier
ARRANGIA. L’installateur propose le français et l’anglais. Il prend en charge les
prérequis **Visual C++ x64** et **WebView2 Runtime** de Microsoft. Les exécutables
Microsoft téléchargés pendant le packaging doivent présenter une signature
Authenticode Microsoft valide avant d’être embarqués. Le bootstrapper WebView2
nécessite Internet lorsque le Runtime manque sur le poste.

L’EXE ARRANGIA reste **sans signature Authenticode**. La signature des prérequis
Microsoft ne constitue pas une signature de l’installateur ARRANGIA.

## Lancement

Workflow : [ARRANGIA — installers from validated v0.3.1](https://github.com/BSM1973/Liberty-ECHO-86/actions/workflows/arrangia-installers.yml).

Le lancement manuel sur `main` expose deux cases :

- `macos` : création du PKG signé et notarisé ; activée par défaut ;
- `windows` : création et qualification d’un nouvel EXE ; désactivée par défaut.

Ne pas recréer Windows lorsqu’un EXE qualifié de ces mêmes binaires est déjà
disponible. Une reprise du job macOS n’exige pas de relancer Windows.

Pour l’intégration initiale, seul un commit dont le message contient explicitement
`[release arrangia]` lance le job macOS. Le marqueur supplémentaire
`[windows installer]` lance aussi le packaging Windows. Un commit ordinaire ne
lance que les contrôles de la procédure ; `[release-center-maintenance]` interdit
les deux jobs de distribution. Les chaînes des autres produits restent séparées.

## Contrôles et preuves

L’import refuse les archives qui changent les fichiers attendus, traversent un
dossier parent ou contiennent des liens et types de fichiers non autorisés. Il
contrôle les versions et architectures. Sur Mac, les signatures ad hoc des trois
bundles sont vérifiées avant toute signature de distribution. Les fichiers VST3
d’origine, y compris `moduleinfo.json`, sont conservés sans réécriture.

Le job Mac signe les trois bundles avec Developer ID, construit le PKG, consulte
l’historique Apple pour bloquer une soumission identique en cours ou déjà acceptée,
puis soumet ce PKG une seule fois et attend le résultat de cette soumission. Le job
ne lance pas le code du plugin avec les secrets Apple. Les PKG intermédiaires et
la réponse Apple restent dans les preuves, avec une désignation de candidat.

Sur Windows, les contrôles installent le produit, comparent les fichiers installés
aux originaux, puis vérifient la désinstallation et la conservation des données
étrangères au produit. Après mise à disposition de chaque artefact final, le
workflow le télécharge de nouveau et vérifie son SHA256. Le PKG téléchargé repasse
également les contrôles de signature, de ticket et de Gatekeeper.

Les artefacts `ARRANGIA-*-release-evidence-<run>-<attempt>` sont conservés même
après un échec. Ils regroupent les journaux, manifestes et résultats réellement
obtenus. Aucun fichier de certificat, mot de passe ou secret Apple ne doit y figurer.

### Si la notarisation n’est pas terminée

Lire la réponse enregistrée et retrouver son identifiant de soumission Apple.
Ne pas soumettre une seconde fois un paquet dont la demande est encore en cours.
Conserver le PKG candidat exact et son SHA256 ; une nouvelle signature crée des
octets différents. Si un contrôle échoue, l’artefact candidat ne doit pas être
présenté comme un installateur notarisé.

Cette procédure ne crée pas de release GitHub publique et n’installe rien sur un
poste utilisateur. La qualification des binaires dans le dépôt produit et les
tests d’installation ne remplacent pas un essai d’écoute dans chaque DAW.

## Références techniques

- [Distribution de WebView2 Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution).
- [Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170).
- [Installations 64 bits avec Inno Setup](https://jrsoftware.org/ishelp/topic_32vs64bitinstalls.htm).
- [Packaging macOS, documentation Apple](https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution).
