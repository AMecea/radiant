<?php
// Short links for the app one folder up.
//
//   POST s/            body: the part of a link after "#"   →  {"id":"k3v9x2a"}
//   GET  s/k3v9x2a     (or s/?id=k3v9x2a)                   →  a page that opens ../#<that part>
//
// A link is kept as one small file in data/, named after its content: the same link
// always gets the same id, and a short link never changes or expires. A short link only
// ever opens this app (the stored text becomes the "#…" of ../), never another site.
//
// Optional: on a host without PHP the app keeps working and "Short link" says it is
// not available. Needs PHP 7.0 or later and a data/ folder this script may write to.

const MAX_BYTES = 100000;   // longest link kept (the part after "#")
const MAX_LINKS = 5000;     // links kept in all; after that, new ones are refused
const MAX_PER_HOUR = 120;   // new links per hour, everybody together
const ID_LENGTH = 7;        // letters and digits in an id (more are added if two links clash)

$dir = __DIR__ . '/data';

function answer($status, $body) {
    http_response_code($status);
    header('Content-Type: application/json; charset=utf-8');
    header('Cache-Control: no-store');
    header('X-Content-Type-Options: nosniff');
    echo json_encode($body);
    exit;
}

function page($status, $html) {
    http_response_code($status);
    header('Content-Type: text/html; charset=utf-8');
    header('X-Content-Type-Options: nosniff');
    header('Referrer-Policy: no-referrer');
    echo '<!doctype html><meta charset="utf-8"><meta name="robots" content="noindex">'
        . '<meta name="viewport" content="width=device-width, initial-scale=1"><title>rReelIT</title>' . $html;
    exit;
}

/** The id a link gets: letters and digits taken from its SHA-256. */
function id_of($text, $length) {
    $alphabet = 'abcdefghijklmnopqrstuvwxyz0123456789';
    $hash = hash('sha256', $text, true);
    $id = '';
    for ($i = 0; $i < $length; $i++) $id .= $alphabet[ord($hash[$i]) % 36];
    return $id;
}

/** Counts one more new link this hour; false when the hour is full. */
function under_hourly_limit($dir) {
    $f = fopen($dir . '/rate.dat', 'c+');
    if (!$f) return false;
    flock($f, LOCK_EX);
    $hour = (string) floor(time() / 3600);
    $parts = explode(' ', trim((string) stream_get_contents($f)));
    $n = (count($parts) === 2 && $parts[0] === $hour) ? (int) $parts[1] : 0;
    $ok = $n < MAX_PER_HOUR;
    if ($ok) {
        ftruncate($f, 0);
        rewind($f);
        fwrite($f, $hour . ' ' . ($n + 1));
    }
    flock($f, LOCK_UN);
    fclose($f);
    return $ok;
}

$method = isset($_SERVER['REQUEST_METHOD']) ? $_SERVER['REQUEST_METHOD'] : 'GET';

// ------------------------------------------------------------------ keep a link
if ($method === 'POST') {
    // only the app next to this script may ask
    if (!empty($_SERVER['HTTP_ORIGIN'])) {
        $from = parse_url($_SERVER['HTTP_ORIGIN'], PHP_URL_HOST);
        $port = parse_url($_SERVER['HTTP_ORIGIN'], PHP_URL_PORT);
        if ($port) $from .= ':' . $port;
        $here = isset($_SERVER['HTTP_HOST']) ? $_SERVER['HTTP_HOST'] : '';
        if (strcasecmp((string) $from, $here) !== 0) answer(403, ['error' => 'Short links are made from the app itself.']);
    }
    $text = file_get_contents('php://input', false, null, 0, MAX_BYTES + 1);
    if ($text === false || $text === '') answer(400, ['error' => 'No link was sent.']);
    if (strlen($text) > MAX_BYTES) answer(413, ['error' => 'This link is too long to shorten.']);
    $text = ltrim($text, '#');
    // what a link's "#…" looks like: name=value, no spaces, no control characters
    if (!preg_match('/^[a-z]{1,8}=/', $text) || preg_match('/[\x00-\x20\x7f"<>\\\\]/', $text) || !preg_match('//u', $text)) {
        answer(400, ['error' => 'That does not look like a link from this app.']);
    }
    if (!is_dir($dir) && !@mkdir($dir, 0755)) answer(500, ['error' => 'The server cannot keep links (no data folder).']);

    for ($length = ID_LENGTH; $length <= ID_LENGTH + 8; $length++) {
        $id = id_of($text, $length);
        $file = $dir . '/' . $id . '.txt';
        if (is_file($file)) {
            if (file_get_contents($file) === $text) answer(200, ['id' => $id]);   // kept before
            continue;                                                             // another link has this id
        }
        $kept = glob($dir . '/*.txt');
        if ($kept !== false && count($kept) >= MAX_LINKS) answer(507, ['error' => 'No room for more short links.']);
        if (!under_hourly_limit($dir)) answer(429, ['error' => 'Too many short links this hour — try again later.']);
        $tmp = $file . '.' . bin2hex(random_bytes(4)) . '.tmp';
        if (file_put_contents($tmp, $text, LOCK_EX) === false || !rename($tmp, $file)) {
            @unlink($tmp);
            answer(500, ['error' => 'The server could not keep the link.']);
        }
        answer(201, ['id' => $id]);
    }
    answer(500, ['error' => 'Could not find a free id.']);
}

// ------------------------------------------------------------------ open a link
if ($method !== 'GET' && $method !== 'HEAD') {
    header('Allow: GET, HEAD, POST');
    answer(405, ['error' => 'Not allowed.']);
}

$id = isset($_GET['id']) ? (string) $_GET['id'] : '';
if ($id === '') {   // s/k3v9x2a, or s/?k3v9x2a
    $path = (string) parse_url(isset($_SERVER['REQUEST_URI']) ? $_SERVER['REQUEST_URI'] : '', PHP_URL_PATH);
    $last = basename($path);
    $query = isset($_SERVER['QUERY_STRING']) ? $_SERVER['QUERY_STRING'] : '';
    $id = preg_match('/^[a-z0-9]+$/', $last) && $last !== 's' ? $last : $query;
}

$text = preg_match('/^[a-z0-9]{' . ID_LENGTH . ',' . (ID_LENGTH + 8) . '}$/', $id) && is_file($dir . '/' . $id . '.txt')
    ? file_get_contents($dir . '/' . $id . '.txt') : false;

if ($text === false) {
    page(404, '<body style="font:16px system-ui,sans-serif;margin:3em auto;max-width:32em;padding:0 1em">'
        . '<h1 style="font-size:20px">This short link was not found</h1>'
        . '<p>It may have been mistyped. <a href="../">Open rReelIT</a></p>');
}

header('Cache-Control: public, max-age=3600');
$target = json_encode('../#' . $text, JSON_HEX_TAG | JSON_HEX_AMP | JSON_HEX_APOS | JSON_HEX_QUOT | JSON_UNESCAPED_SLASHES);
page(200, '<script>location.replace(' . $target . ');</script>'
    . '<noscript><p>rReelIT needs JavaScript. <a href="../">Open rReelIT</a></p></noscript>');
