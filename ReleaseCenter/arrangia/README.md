# ARRANGIA — installateurs de la version 0.5.0

Cette procédure du **Liberty Release Center** importe les binaires déjà validés
de `BSM1973/Liberty-Arrangia`. Elle ne compile ni le plugin, ni JUCE, ni son
interface. Les certificats restent dans les secrets du dépôt du Release Center.

## Source figée

- Commit produit : `43678166c26d8c2a86f553d351943986eff2f86a`.
- [Compilation native et qualification, passe 13](https://github.com/BSM1973/Liberty-Arrangia/actions/runs/49754477669).
- [Qualification de l’interface](https://github.com/BSM1973/Liberty-Arrangia/actions/runs/49754477441).
- Révision JUCE : `e929d107f59a7d14d826236bbe66fcc4ee46fdc8`.
- Artefact macOS universel : `16979007279`, `ARRANGIA-macOS-universal-unsigned-development-13`.
- Artefact Windows x64 : `16977339431`, `ARRANGIA-Windows-x64-unsigned-development-13`.

Les deux workflows ont réussi sur ce même commit `main`, événement `push`.
Les archives de distribution internes sont figées par leurs SHA256 :

| Archive | SHA256 | Charge décompressée |
|---|---|---|
| `ARRANGIA-0.5.0-macOS-universal-unsigned-development.zip` | `38ae42255511822420a615d2945823b9ad9bde3899ca93641f6e0b026120f47f` | 67 690 802 octets, 17 fichiers |
| `ARRANGIA-0.5.0-Windows-x64-unsigned-development.zip` | `6ccb126b247c2ba48f514ce1fde4222364f5f47c8dec2c0d2cf19d24d68e7257` | 16 949 039 octets, 6 fichiers |

Les trois bundles Mac sont universels `x86_64`/`arm64`, version `0.5.0`, avec un
minimum macOS `11.0` pour chaque architecture. L’AU conserve `aumu/Arng/Lbms`
et sa version empaquetée vaut `1280`. Les deux binaires Windows sont x64,
version PE `0.5.0.0`, construits avec MSVC `14.44.35207` ; les prérequis
Microsoft prévus sont conservés. Les deux archives passent les limites et la
liste exacte de fichiers de l’importateur, sans relâcher les contrôles.

Les jobs passent `--expected-version 0.5.0` à l’importateur pour refuser une
approbation d’une autre version avant tout appel API. Les identifiants produit,
reçus Mac, AppId Windows et destinations sont conservés pour permettre la mise à
jour des installations existantes. Les artefacts
`ARRANGIA-hosted-test-fixture-*` servent uniquement à la CI produit ; ils ne font
jamais partie des archives approuvées ni des installateurs.

`approved-build.json` conserve les identifiants, les noms et les SHA256 des
archives approuvées. L’import contrôle les runs réussis, leur dépôt, leur commit,
leur branche et le workflow attendu, puis les métadonnées des artefacts et les
octets téléchargés. Un artefact expiré, absent ou différent arrête la procédure.
Il n’existe aucun choix automatique du « dernier build » ni fallback de compilation.

## Nouveautés de cette livraison

Le navigateur musical réunit dix familles, les styles, les sessions d’usine,
les sessions personnelles, les favoris et des filtres combinables. L’interface
démarre en français et mémorise le choix FR/EN en dehors de l’état musical.
Le bouton « Charger un plug-in… » est visible dans la navigation globale et
sur chacune des six tranches de musicien. Le catalogue des instruments installés
peut être recherché et filtré par fabricant ou format ; l’analyse d’un dossier
ordinaire, sa progression, son annulation et ses diagnostics sont pris en charge.

La qualification source comprend 31 contrôles de hosting sur Windows et 33 sur
Mac, 26 contrôles de l’éditeur natif sur chaque système et AUval sur Mac.
Les fixtures VST3 et AU conservent leurs quatre canaux de sortie natifs, dont
deux canaux principaux rendus. Les fixtures restent exclusivement dans les
preuves de développement. Ces contrôles ne certifient pas tous les instruments
commerciaux.

## Livrables

| Système | Fichier | Contenu |
|---|---|---|
| macOS 11+, Intel et Apple Silicon | `LIBERTY-arrangia-macOS-Universal-v0.5.0-SIGNED-NOTARIZED.pkg` | AU, VST3 et application autonome, formats sélectionnables |
| Windows 10/11, x64 | `LIBERTY-arrangia-Windows-x64-v0.5.0-UNSIGNED.exe` | VST3 et application autonome, désinstallateur Windows |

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

Workflow : [ARRANGIA — installers from validated v0.5.0](https://github.com/BSM1973/Liberty-ECHO-86/actions/workflows/arrangia-installers.yml).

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

### Autorisation macOS de charger des instruments tiers

La signature de distribution conserve **Hardened Runtime**. Seule
`ARRANGIA.app` reçoit l’entitlement booléen
`com.apple.security.cs.disable-library-validation=true`, défini dans
`macos/Standalone.entitlements.plist`. Il permet au processus autonome de
charger un instrument signé par un autre développeur. Aucune exception JIT,
mémoire exécutable non signée ou injection de bibliothèques n’est ajoutée.
Les bundles AU et VST3 ne reçoivent aucun entitlement ; les plugins chargés dans
une DAW héritent des permissions du processus hôte.

`package_support.py` relit avec `codesign` les entitlements de **chacune des deux
architectures**, exige la signature Developer ID avec horodatage sécurisé et
Hardened Runtime, puis rejette toute clé inattendue ou manquante. Ce contrôle
s’applique aux bundles signés, au contenu du PKG avant notarisation, à celui du
PKG agrafé, puis au PKG réellement téléchargé depuis l’artefact final.

Les preuves comprennent `*-entitlements.json`,
`package-entitlements-before-notary.json`, `package-entitlements-final.json` et
`downloaded-package-entitlements.json`. Chaque rapport énumère les architectures
et les entitlements effectivement lus. Les tests portables utilisent des sorties
`codesign` simulées pour vérifier les refus ; seul le job Mac vérifie une vraie
signature. Ce contrôle ne prétend pas valider l’exécution de tous les instruments
tiers ni leurs exigences particulières.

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

### Reprise du paquet signé 0.5.0

Le [run de packaging 49757420147](https://github.com/BSM1973/Liberty-ECHO-86/actions/runs/49757420147)
a qualifié et livré l’EXE Windows. Sur Mac, l’installation de contrôle, la
signature Developer ID et les contrôles du paquet ont réussi. L’ancienne
authentification Apple ID a ensuite reçu HTTP 401 lors de la lecture de
l’historique, **avant toute soumission**.

Le workflow [ARRANGIA — notarize the preserved 0.5.0 candidate](https://github.com/BSM1973/Liberty-ECHO-86/actions/workflows/arrangia-resume-notarization.yml)
reprend uniquement le candidat conservé dans l’artefact de preuves
`16978786848`, issu du commit Release Center
`f528e5f0ade2f70c425291ac1e7824f143e25c12` :

- archive de preuves SHA256 : `8bacfb55483fbeae6a286c16bc93c516a4d06c2158a1c10c8bc2d0fa06e8620d` ;
- paquet candidat SHA256 : `5ce8d35014f8ccf60bbafc3695aece364a2a3fd1b89b8a210022033075f8a54d` ;
- paquet candidat : `LIBERTY-arrangia-macOS-Universal-v0.5.0-CANDIDATE-NOT-FOR-DISTRIBUTION.pkg`.

La préparation télécharge le ZIP REST exact et vérifie les sources qualifiées,
la provenance du run, les empreintes, la signature et les entitlements du paquet.
Elle n’utilise aucun secret Apple. La notarisation utilise ensuite la clé App
Store Connect déjà configurée dans le Release Center. Elle exige que l’équipe
de cette clé corresponde à celle de la signature et que la clé puisse relire la
soumission ARRANGIA 0.4.0 acceptée
`94867c05-c3dd-4af9-a663-f67a8b015e2a`, avant de consulter l’historique du nouveau
candidat.

La clé privée est temporaire, protégée et exclue des preuves. La reprise ne
recompile pas, ne signe pas une seconde fois le paquet, ne reconstruit pas
l’installateur Windows et ne relance pas une soumission Apple existante.
Le groupe de concurrence est commun au premier workflow Mac. Les contrôles
Apple Accepted, agrafage, Gatekeeper, entitlements et téléchargement réel de
l’artefact final restent obligatoires.

Cette procédure ne crée pas de release GitHub publique et n’installe rien sur un
poste utilisateur. La qualification des binaires dans le dépôt produit et les
tests d’installation ne remplacent pas un essai d’écoute dans chaque DAW.

## Références techniques

- [Distribution de WebView2 Runtime](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution).
- [Microsoft Visual C++ Redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170).
- [Installations 64 bits avec Inno Setup](https://jrsoftware.org/ishelp/topic_32vs64bitinstalls.htm).
- [Packaging macOS, documentation Apple](https://developer.apple.com/documentation/xcode/packaging-mac-software-for-distribution).
- [Exception de validation des bibliothèques, documentation Apple](https://developer.apple.com/documentation/bundleresources/entitlements/com.apple.security.cs.disable-library-validation).
- [Hardened Runtime et héritage des entitlements, documentation Apple](https://developer.apple.com/documentation/security/hardened-runtime).
