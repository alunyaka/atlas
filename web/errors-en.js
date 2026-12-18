// The API returns plain text. Match complete messages, never words inside a
// path, a source token or a user-supplied value. Keep diagnostics as plain text.
const messages = {
  // Requests, sessions and permissions
  'Нужен JSON': 'Send the request as JSON.',
  'Нужен запрос от 1 байта до 16 МиБ': 'The request body must be between 1 byte and 16 MiB.',
  'Некорректный JSON': 'Invalid JSON.',
  'Ожидается объект JSON': 'Expected a JSON object.',
  'Неизвестный метод': 'Unknown API endpoint.',
  'Метод не поддерживается': 'This HTTP method is not supported.',
  'Страница не найдена': 'Page not found.',
  'Внутренняя ошибка Atlas. Смотрите журнал сервера.': 'Internal Atlas error. Check the server log.',
  'Некорректные параметры': 'Invalid request parameters.',
  'Неизвестный запрос': 'Unknown request.',
  'Действие недоступно': 'This action is unavailable.',
  'Проверьте имя и пароль': 'Check your username and password.',
  'Слишком много попыток. Повторите через пять минут.':
    'Too many sign-in attempts. Try again in five minutes.',
  'Неверное имя или пароль': 'Incorrect username or password.',
  'Нет доступа CI': 'CI access denied.',
  'Войдите в Atlas': 'Sign in to Atlas.',
  'Обновите сеанс': 'Reload the page to refresh your session.',
  'Проект не найден': 'Project not found.',
  'Сервер не вернул данные проекта': 'The server returned no project data.',
  'Ошибка соединения': 'Connection failed.',
  'Браузер не сохранил сеанс. Откройте Atlas в отдельной вкладке по HTTPS.':
    'Your browser did not save the session. Open Atlas in a separate tab over HTTPS.',
  'У вас пока нет проектов. Попросите администратора назначить роль.':
    'You have no projects yet. Ask your administrator to assign you a role.',
  'Нет доступа к проекту.': 'You do not have access to this project.',
  'Нужны права analysis,code,tests. Доступ к аналитике обязателен.':
    'Set permissions for analysis, code and tests. Access to analysis is required.',
  'Нужен корректный email автора коммита': 'Enter a valid email address for the commit author.',
  'Длина пароля от 12 до 256 символов': 'Passwords must be between 12 and 256 characters long.',
  'Пароли не совпадают': 'The passwords do not match.',

  // Projects and repositories
  'Укажите хост Git': 'Enter the Git host.',
  'Укажите идентификатор': 'Enter an ID.',
  'ID должен начинаться с буквы или цифры и содержать только A–Z, a–z, 0–9, _ или -':
    'Start the ID with a letter or digit. Use only A–Z, a–z, 0–9, underscores and hyphens.',
  'Нужен HTTPS-адрес проекта без параметров и пароля':
    'Enter an HTTPS project URL without a password or query parameters.',
  'Выберите GitHub или GitLab': 'Choose GitHub or GitLab.',
  'Репозиторий не найден': 'Repository not found.',
  'Проверьте доступность репозитория': 'Check the repository availability setting.',
  'Этот идентификатор репозитория уже занят': 'This repository ID is already in use.',
  'Проверьте адрес и основную ветку': 'Check the repository URL and default branch.',
  'Хост не разрешён в ATLAS_GIT_HOSTS': 'ATLAS_GIT_HOSTS does not allow this host.',
  'Укажите сайт репозитория': 'Enter the repository web URL.',
  'Основная ветка не найдена': 'Default branch not found.',
  'Укажите название проекта': 'Enter a project name.',
  'Задайте три слоя проекта': 'Set up all three project layers.',
  'Настройки изменились. Обновите страницу.': 'The settings have changed. Reload the page.',
  'Этот ID проекта уже занят': 'This project ID is already in use.',
  'Слишком много файлов': 'Too many files.',
  'Во время проверки обновился слой. Повторите сохранение.':
    'A layer changed during validation. Try saving again.',
  'В проекте есть черновики. Завершите их перед изменением путей.':
    'Finish the pending drafts in this project before changing the file paths.',
  'Нужны относительные подкаталоги Git без скрытых компонентов':
    'Use relative paths to Git subdirectories without hidden path segments.',
  'Этот проект уже подключён': 'This project is already connected.',
  'Нет указанной основной ветки': 'The specified default branch does not exist.',
  'У проекта нет слоёв API': 'This project has no API layers.',
  'Запись не найдена': 'Entry not found.',

  // Model loading, editing and reports
  'Нет манифеста или проект больше 4 МиБ': 'The manifest is missing or the project exceeds 4 MiB.',
  'Недопустимый файл или размер больше 1 МиБ': 'The file is invalid or exceeds 1 MiB.',
  'Проверьте пути. Один из файлов указан как каталог.':
    'Check the paths. One of the files is also listed as a directory.',
  'Отчёт не соответствует модели или формату Atlas':
    'The report does not match the model or the Atlas report format.',
  'Модель не проходит проверку. Попросите владельца проверить все слои.':
    'Model validation failed. Ask the project owner to check all layers.',
  'Состав файлов отличается от основной ветки. Проверьте манифест.':
    'The file list differs from the default branch. Check the manifest.',
  'Настройки изменились. Обновите проект.': 'The settings have changed. Reload the project.',
  'Не удалось прочитать модель. Попросите владельца проверить пути.':
    'Atlas could not read the model. Ask the project owner to check the file paths.',
  'Настройки слоёв изменились': 'The layer settings have changed.',
  'Ветка недоступна': 'This branch is unavailable.',
  'Нужен SHA ревизии': 'Provide the revision SHA.',
  'Версия не принадлежит ветке': 'This revision does not belong to the branch.',
  'Не удалось прочитать манифест выбранной версии.':
    'Atlas could not read the manifest for the selected revision.',
  'Изменился продукт или формат манифеста.': 'The product or manifest format has changed.',
  'Аналитика выбранной версии недоступна.': 'The analysis layer is unavailable for the selected revision.',
  'Аналитика выбранной версии не прошла проверку.':
    'The analysis layer failed validation for the selected revision.',
  'Основная модель некорректна. Обратитесь к владельцу.':
    'The model on the default branch is invalid. Contact the project owner.',
  'Изменились настройки слоёв. Обновите проект.': 'The layer settings have changed. Reload the project.',
  'Манифест рабочей ветки изменён': 'The manifest on the working branch has changed.',
  'Файлы удалены в Git': 'Files were deleted in Git.',
  'Недопустимое изменение файла': 'This file change is not allowed.',
  'Сохраните изменения разных репозиториев по отдельности.': 'Save changes to each repository separately.',
  'Неверный формат черновика': 'Invalid draft format.',
  'Ветка изменилась. Сопоставьте новую версию с черновиком.':
    'The branch has changed. Compare the latest revision with your draft.',
  'Обновите страницу. Ветка уже изменилась.': 'The branch has changed. Reload the page.',
  'Этот идентификатор уже используется.': 'This ID is already in use.',
  'Введите сообщение коммита.': 'Enter a commit message.',
  'Нет доступных для редактирования файлов.': 'There are no files you can edit.',
  'Доступ к файлам изменился. Черновик сохранён.': 'File permissions have changed. Your draft is saved.',

  // Layers and pipeline publications
  'Ожидается первая публикация слоёв через API': 'Waiting for the first upload of each API layer.',
  'Снимок проекта недоступен': 'This project snapshot is unavailable.',
  'Публикация недоступна': 'This publication is unavailable.',
  'Модель больше 4 МиБ': 'The model exceeds 4 MiB.',
  'Пайплайн передаёт только файлы Atlas': 'The pipeline only sends Atlas files.',
  'Нет изменений для коммита': 'No changes to commit.',
  'Ветка изменилась': 'The branch has changed.',
  'Изменения разных репозиториев надо фиксировать по отдельности.':
    'Commit changes to each repository separately.',
  'Этот слой обновляется через API': 'This layer receives updates through the API.',
  'Проверьте проект и слой': 'Check the project and layer.',
  'Слой не найден': 'Layer not found.',
  'Выберите действие с ключом': 'Choose an action for the key.',
  'Обновите настройки проекта': 'Reload the project settings.',
  'Слой подключён через Git': 'This layer uses Git.',
  'Статус ключа изменился. Обновите страницу.': 'The key status has changed. Reload the page.',
  'Нет доступа к публикации слоя': 'You do not have permission to publish this layer.',
  'Нужны repository, branch, commit, sequence и files':
    'Include only the five required fields repository, branch, commit, sequence and files.',
  'Ветка или репозиторий не совпадают с настройками слоя':
    'The branch or repository does not match the layer settings.',
  'Нужен полный SHA коммита': 'Provide the full commit SHA.',
  'Нужен положительный целый номер публикации': 'The publication sequence number must be a positive integer.',
  'Отправьте все и только те файлы .atlas, которые перечислены в настройках слоя':
    'Send exactly the .atlas files listed in the layer settings.',
  'Ожидается текст UTF-8': 'Expected UTF-8 text.',
  'Превышен размер файла или модели': 'The file or model exceeds the size limit.',
  'Настройки изменились. Повторите публикацию.': 'The settings have changed. Publish again.',
  'Настройки слоя изменились': 'The layer settings have changed.',
  'Для этого коммита уже принят другой набор файлов':
    'Atlas already accepted different files for this commit.',
  'Эта версия уже заменена более новой': 'A newer version has replaced this one.',
  'Устаревший номер публикации': 'Use a higher publication sequence number.',
  'Не удалось собрать модель. Проверьте согласованность слоёв в Atlas.':
    'Atlas could not build the model. Check that the layers are consistent.',
  'Изменился идентификатор продукта': 'The product ID has changed.',
  'Укажите от 1 до 128 файлов Atlas': 'Specify between 1 and 128 Atlas files.',
  'Укажите HTTPS-адрес API публикации. HTTP допустим только локально.':
    'Use HTTPS for the publishing API URL. HTTP is allowed only for local connections.',
  'Публикация из тега запрещена. Запустите задание для ветки.':
    'You cannot publish from a tag. Run the job on a branch.',
  'Передайте ключ в переменной окружения ATLAS_LAYER_TOKEN':
    'Set the ATLAS_LAYER_TOKEN environment variable to the layer key.',
  'Укажите --branch, --commit и --sequence либо используйте переменные GitLab CI или GitHub Actions':
    'Set --branch, --commit and --sequence or use the GitLab CI or GitHub Actions environment variables.',
  'Проверьте адрес сервера и права пайплайна.': 'Check the server URL and pipeline permissions.',

  // Git
  'Нужен относительный путь без специальных компонентов.':
    'Use a relative path without special path segments.',
  'Ожидается полный SHA коммита.': 'Expected a full commit SHA.',
  'Проверьте путь к локальному репозиторию.': 'Check the local repository path.',
  'Укажите URL HTTPS или SSH без секретов либо путь к локальному bare-репозиторию.':
    'Enter an HTTPS or SSH URL without secrets, or the path to a local bare repository.',
  'Размер файла превышает 1 МиБ.': 'The file exceeds 1 MiB.',
  'Двоичные файлы не поддерживаются.': 'Binary files are not supported.',
  'Требуется текст в UTF-8.': 'Use UTF-8 text.',
  'Не задана основная ветка.': 'Set a default branch.',
  'Кэш не может быть символьной ссылкой.': 'The cache cannot be a symbolic link.',
  'Для этого репозитория нужен отдельный кэш.': 'This repository needs its own cache.',
  'Не удалось открыть кэш Git.': 'Atlas could not open the Git cache.',
  'Истекло время операции Git. Обновите состояние ветки.': 'The Git operation timed out. Refresh the branch.',
  'Слишком большой объём данных Git.': 'Git returned too much data.',
  'Не удалось выполнить Git.': 'Atlas could not run Git.',
  'Ветка не найдена.': 'Branch not found.',
  'Допустимо от 1 до 100 коммитов.': 'Select between 1 and 100 commits.',
  'Неверные данные коммита.': 'Invalid commit data.',
  'Не удалось проверить историю ветки.': 'Atlas could not verify the branch history.',
  'Ожидается SHA коммита.': 'Expected a commit SHA.',
  'Допустимы только обычные файлы без ссылок и подмодулей.':
    'Only regular files are supported. Symbolic links and submodules are not allowed.',
  'Пути файлов должны быть в UTF-8.': 'File paths must use UTF-8.',
  'Разрешены только файлы .atlas': 'Only .atlas files are allowed.',
  'Неверный корень проекта.': 'Invalid project root.',
  'Проект превышает ограничения размера Atlas.': 'The project exceeds the Atlas size limits.',
  'Нужны atlas.project.json и файлы *.atlas.': 'Include atlas.project.json and the *.atlas files.',
  'Скрытые файлы не поддерживаются.': 'Hidden files are not supported.',
  'Исходный файл не найден.': 'Source file not found.',
  'Изменения разрешены только в рабочих ветках atlas/*.':
    'You can only edit files on atlas/* working branches.',
  'Ветка уже существует, изменилась или отклонила запись. Обновите её.':
    'The branch already exists, has changed or rejected the push. Refresh the branch.',
  'Не удалось подтвердить публикацию. Обновите состояние ветки.':
    'Atlas could not confirm the push. Refresh the branch.',
  'Вершина ветки изменилась. Обновите её.': 'The branch tip has changed. Refresh the branch.',
  'Проверьте автора и сообщение коммита.': 'Check the commit author and message.',
  'Укажите изменённые файлы модели.': 'Specify the model files you changed.',
  'Можно менять только существующие файлы *.atlas.': 'You can only edit existing *.atlas files.',
  'Нет изменений для коммита.': 'No changes to commit.',
  'Не удалось создать временный индекс Git.': 'Atlas could not create a temporary Git index.',

  // Atlas syntax, manifest and source locations. DSL keywords stay literal.
  'требуется UTF-8': 'Use UTF-8 encoding.',
  'незакрытая строка': 'Unterminated string.',
  'ожидалась строка в двойных кавычках': 'Expected a double-quoted string.',
  'некорректная строка JSON': 'Invalid JSON string.',
  'строка не может быть пустой': 'A string cannot be empty.',
  'поддерживается только версия atlas "0.1"': 'Only atlas "0.1" is supported.',
  'поддерживаются версии atlas "0.1" и "1.0"': 'Supported atlas versions are "0.1" and "1.0".',
  'дополнительный слой требует atlas 1.0': 'An additional layer requires atlas 1.0.',
  'нужны слои analysis, code, tests и допустимые имена дополнительных слоёв':
    'Include the analysis, code and tests layers and use valid names for additional layers.',
  'meta ожидает строку, безопасное число JSON или true/false':
    'meta expects a string, a safe JSON number, true or false.',
  'пустой блок meta': 'An empty meta block is not allowed.',
  'допускается только один product в проекте': 'A project can have only one product declaration.',
  'group требует от 1 до 16 непустых названий через /':
    'group requires 1 to 16 nonempty names separated by /',
  'link требует абсолютный HTTP(S) URL с хостом без логина и пароля':
    'link requires an absolute HTTP or HTTPS URL with a host and no username or password.',
  'file требует уникальный относительный путь': 'file requires a unique relative path.',
  'artifact требует technology или file': 'artifact requires technology or file.',
  'статус done требует handler': 'The done status requires a handler.',
  'source должен быть относительным путём без скрытых сегментов':
    'source must be a relative path without hidden segments.',
  'table требует parent типа database': 'A table requires a parent of type database.',
  'манифест должен быть обычным файлом без символьной ссылки':
    'The manifest must be a regular file. Symbolic links are not allowed.',
  'некорректный JSON': 'Invalid JSON.',
  'ожидаются только ключи format, product, layers':
    'The manifest must contain exactly the keys format, product and layers.',
  'поддерживается только format atlas-project/1': 'Only the atlas-project/1 format is supported.',
  'поле product должно содержать идентификатор продукта': 'The product field must contain a product ID.',
  'в layers ожидаются только ключи analysis, code, tests':
    'The layers field must contain exactly the keys analysis, code and tests.',
  'символьные ссылки на файлы проекта запрещены': 'Symbolic links to project files are not allowed.',
  'не найдены файлы *.atlas': 'No *.atlas files found.',
  'в проекте отсутствует product': 'The project is missing a product declaration.',
  'ожидается относительный путь::функция или класс - начало:конец':
    'Expected relative/path::function - start:end or relative/path::class - start:end.',
  'укажите функцию или класс': 'Specify a function or class.',
  'укажите две положительные строки через двоеточие': 'Enter two positive line numbers separated by a colon.',
  'последняя строка раньше первой': 'The end line precedes the start line.',

  // Report diagnostics
  '--atlas-revision требует полный SHA из 40 символов': '--atlas-revision requires a full 40-character SHA.',
  'Для отчёта нужен Git с HEAD или --atlas-revision':
    'To generate a report, use a Git repository with HEAD or set --atlas-revision.',
  '--atlas-revision не совпадает с текущим HEAD': '--atlas-revision does not match the current HEAD.',
  'Для отчёта нужен чистый репозиторий с SHA-1': 'Reports require a clean Git repository that uses SHA-1.',
  'Нужна метка --atlas-environment от 1 до 120 печатных символов':
    'Set --atlas-environment to a label with 1 to 120 printable characters.',
  'Atlas — повтор запуска в одном отчёте': 'Atlas — The same test ran twice in one report.',
  'Atlas — нет запущенных тестов с привязкой к модели':
    'Atlas — None of the tests that ran are linked to the model.',
  'Во время тестов изменилась ревизия Git': 'The Git revision changed during the test run.',
  'Atlas поддерживает только однопроцессный запуск pytest':
    'Atlas requires pytest to run in a single process.',
}

// Capture only the variable parts of known server templates. The settings
// form uses the leading layer ID to highlight the relevant fields.
const templates = [
  [/^Проверьте слой ((?:analysis|code|tests)(?:\.\w+)?)$/, 'Check the $1 layer.'],
  [/^((?:analysis|code|tests)(?:\.\w+)?) — выберите Git или API$/, '$1 — Choose Git or API.'],
  [/^((?:analysis|code|tests)(?:\.\w+)?) — выберите доступный репозиторий$/, '$1 — Select an available repository.'],
  [/^((?:analysis|code|tests)(?:\.\w+)?) — укажите путь к \.atlas$/, '$1 — Enter the path to an .atlas file.'],
  [
    /^((?:analysis|code|tests)(?:\.\w+)?) — нужен относительный путь к файлу \.atlas$/,
    '$1 — Use a relative path to an .atlas file.',
  ],
  [/^((?:analysis|code|tests)(?:\.\w+)?) — один и тот же файл указан дважды$/, '$1 — The same file is listed twice.'],
  [/^((?:analysis|code|tests)(?:\.\w+)?) — проверьте название ветки$/, '$1 — Check the branch name.'],
  [/^([\w-]+) — основная ветка не найдена$/, '$1 — Default branch not found.'],
  [
    /^Git (\S+) завершился ошибкой\. Проверьте репозиторий и доступ\.$/,
    'Git $1 failed. Check the repository and your permissions.',
  ],
  [/^Файл (.+) назначен дважды$/, 'File $1 is assigned twice.'],
  [/^Файл (.+) не найден$/, 'File $1 was not found.'],
  [/^Недопустимый или повторный путь (.+)$/, 'Invalid or duplicate path $1'],
  [/^Нужен обычный файл без символьных ссылок (.+)$/, 'Expected a regular file with no symbolic links at $1'],

  // Parser and model validation
  [/^лишний символ (.+)$/, 'Unexpected character $1'],
  [/^нужен пробел перед (.+)$/, 'Insert a space before $1'],
  [/^повторное объявление \(([\w/]+)\) ([\w.]+)$/, 'Duplicate $1 declaration for $2'],
  [/^не найдено объявление \(([\w/]+)\) ([\w.]+)$/, 'No $1 declaration found for $2'],
  [/^недопустимый идентификатор (.+)$/, 'Invalid identifier $1'],
  [/^повтор в списке ([\w.]+)$/, 'Duplicate entry $1 in the list.'],
  [/^объявление (\w+) недопустимо в слое ([\w.]+)$/, 'The $2 layer does not allow $1 declarations.'],
  [/^недопустимый слой (.+)$/, 'Invalid layer $1'],
  [/^недопустимое имя свойства или пространства (.+)$/, 'Invalid property or namespace name $1'],
  [/^элементы списка (\w+) должны быть одного типа$/, 'All values in the $1 list must have the same type.'],
  [/^extend (\w+) недопустимо в слое ([\w.]+)$/, 'The $2 layer does not allow extend $1.'],
  [/^namespace должен совпадать с именем слоя (\w+)$/, 'The namespace must match the layer name $1.'],
  [/^конфликт extend (\w+) ([\w.]+) — ([\w.]+)$/, 'Conflicting extend $1 $2 — $3'],
  [/^в модуле (\w+) уже есть initial (\w+)$/, 'Module $1 already has an initial state named $2'],
  [/^в модуле (\w+) отсутствует initial$/, 'Module $1 is missing an initial state.'],
  [
    /^шаг (\w+) требует ([\w.]+), текущее состояние ([\w.]+)$/,
    'Step $1 requires $2. The current state is $3',
  ],
  [/^для input (\w+) запрещено via$/, 'Input $1 does not allow via.'],
  [/^для event (\w+) требуется via$/, 'Event $1 requires via.'],
  [/^via (\w+) должен ссылаться на более ранний шаг$/, 'via $1 must refer to an earlier step.'],
  [/^шаг (\w+) не выпускает event (\w+)$/, 'Step $1 does not emit event $2'],
  [/^недопустимый parent для (\w+)$/, 'Invalid parent for $1'],
  [
    /^placement (x|y|width|height) требует целое число от (\d+) до (\d+)$/,
    'placement $1 requires an integer from $2 to $3.',
  ],
  [
    /^разрыв path перед (\w+), ожидается связь из (\w+)$/,
    'Broken path before $1. Expected a connection from $2',
  ],
  [/^из final (\w+) невозможен переход$/, 'A transition cannot start from final state $1'],
  [/^emit принимает только event, получен input (\w+)$/, 'emit accepts only events. Received input $1'],
  [/^компонент (\w+) отсутствует в path перехода$/, 'Component $1 is missing from the transition path.'],
  [
    /^связь (\w+) для call отсутствует в path перехода$/,
    'The transition path is missing the connection $1 used by call.',
  ],

  // Manifest and source links
  [/^повтор ключа (.+)$/, 'Duplicate key $1'],
  [/^не удалось прочитать манифест UTF-8 \((.+)\)$/, 'Could not read the UTF-8 manifest ($1)'],
  [/^слой ([\w.]+) должен содержать список файлов$/, 'The $1 layer must contain a list of files.'],
  [/^неизвестный путь в слое ([\w.]+) — (.+)$/, 'Unknown path in the $1 layer — $2'],
  [/^файл (.+) указан повторно$/, 'File $1 is listed more than once.'],
  [/^файл (.+) не указан в layers$/, 'File $1 is missing from layers.'],
  [
    /^в atlas\.project\.json указан другой product (\w+)$/,
    'atlas.project.json specifies a different product ID, $1',
  ],
  [/^недопустимый путь (.+)$/, 'Invalid path $1'],
  [/^символьная ссылка в пути (.+)$/, 'Symbolic link in path $1'],
  [/^файл (.+) не найден$/, 'File $1 was not found.'],
  [
    /^для проверки обработчика или теста нужен файл \.py, получен (.+)$/,
    'Checking a handler or test requires a .py file. Received $1',
  ],
  [/^не удалось разобрать Python в (.+)$/, 'Could not parse Python in $1'],
  [/^некорректное имя обработчика (.+)$/, 'Invalid handler name $1'],
  [
    /^(.+) — нужен корневой каталог репозитория без символьной ссылки$/,
    '$1 — Use the repository root directory without a symbolic link.',
  ],
  [
    /^обработчик (.+) не найден в репозитории, уточните source$/,
    'Handler $1 was not found in the repository. Check source.',
  ],
  [/^обработчик (.+) не найден в (.+)$/, 'Handler $1 was not found in $2'],
  [/^(.+) содержит (\d+) строк, запрошена (\d+)$/, 'Requested line $3 is beyond the end of $1 (line $2).'],
  [/^поддерживается только pytest, указан (.+)$/, 'Only pytest is supported. Received $1'],
  [/^ожидался путь\.py::\[Класс::\]функция, получено (.+)$/, 'Expected path.py::[Class::]function, got $1'],
  [/^не найден тест (.+)$/, 'Test $1 was not found.'],
  [/^Atlas — нет привязки теста для (.+)$/, 'Atlas — No test binding found for $1'],
  [/^Atlas — несколько тестов для (.+)$/, 'Atlas — Multiple tests are linked to $1'],
  [/^Atlas — неполная или неверная трасса у (.+)$/, 'Atlas — Incomplete or invalid trace for $1'],
  [/^Не удалось сохранить отчёт Atlas — (.+)$/, 'Could not save the Atlas report — $1'],
  [/^Atlas (\w+) — лишний шаг (.+)$/, 'Atlas $1 — Unexpected step $2'],
  [/^Atlas (\w+) — ожидался ([\w.]+ via \w+), получен (.+)$/, 'Atlas $1 — Expected $2, got $3'],
  [/^Atlas (\w+) — чужая или повторная проверка (.+)$/, 'Atlas $1 — Unrelated or duplicate check $2'],
  [/^Atlas (\w+) — не выполнено (\w+) — (.+)$/, 'Atlas $1 — Check $2 failed — $3'],
]

function translate(text) {
  if (Object.hasOwn(messages, text)) return messages[text]
  // The parser builds the list of expected keywords. The unexpected token
  // may be a quoted string containing the same delimiters in any language.
  const expected = /^ожидалось (значение|[a-z][a-z0-9]*(?: или [a-z][a-z0-9]*)*|->|[{},.:\[\]]), получено (.+)$/.exec(text)
  if (expected) {
    const choices = expected[1] === 'значение' ? 'a value' : expected[1].replaceAll(' или ', ' or ')
    const actual = expected[2] === 'конец файла' ? 'end of file' : expected[2]
    return 'Expected ' + choices + ', got ' + actual
  }
  for (const [pattern, replacement] of templates) {
    if (pattern.test(text)) return text.replace(pattern, replacement)
  }
  return text
}

export function englishMessage(message) {
  if (typeof message !== 'string' || !/[А-Яа-яЁё]/.test(message)) return message
  const comparison = /^(Левая|Правая) версия · (.+)$/.exec(message)
  if (comparison) {
    const side = comparison[1] === 'Левая' ? 'Left' : 'Right'
    const body = translate(comparison[2])
    return body === comparison[2] ? message : side + ' revision · ' + body
  }
  // Keep the address for the editor's jump-to-line action and preserve the
  // optional binding name in source link diagnostics.
  const address = /^(?:.+?:\d+: )?(?:(?:implement|test) [\w.]+ — )?/.exec(message)[0]
  const layer = /^(?:analysis|code|tests)(?:\.\w+)? — [\w-]+\/.+?\.atlas · /.exec(message)?.[0]
  const prefix = layer || address
  if (prefix) {
    const body = message.slice(prefix.length)
    const translated = translate(body)
    if (translated !== body) return prefix + translated
  }
  return translate(message)
}
