"""Request ranked packages from the DriverPack selection service over HTTPS."""
import json
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import catalog

ENDPOINT = 'https://update.drp.su/api/select'
BASE = 'https://dl.driverpack.io/driverpacks/repack'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def select(devices, build, stop):
    """Return candidates by query ID, keeping service failures distinct from empty results."""
    queries = {}
    for device in devices:
        ids = tuple(dict.fromkeys(x.upper() for x in device.get('Ids', [])
                                  if isinstance(x, str) and catalog.ID_RE.fullmatch(x) and len(x) <= 512))
        if ids:
            queries.setdefault(ids, []).append(device['Instance'])
    results = {}
    items = list(queries)
    for offset in range(0, len(items), 64):
        if stop():
            break
        batch = items[offset:offset + 64]
        # A machine can have several identical peripherals. Never transmit serials
        # from instance paths and never assign an ambiguous reply to either device.
        payload = {'devices': [{'deviceId': ids[0], 'hardwareId': list(ids)} for ids in batch],
                   'windows': {'ver': '10.0', 'arch': '64', 'build': build},
                   'model': {}, 'limit': 5, 'useRank': {'filter': False, 'sort': True}}
        request = Request(ENDPOINT, data=json.dumps(payload).encode(),
                          headers={'Content-Type': 'application/json', 'Accept': 'application/json',
                                   'User-Agent': 'DriverFinder/0.7.26'})
        try:
            with build_opener(NoRedirect()).open(request, timeout=12) as response:
                raw = response.read(4 * 1024**2 + 1)
            if len(raw) > 4 * 1024**2:
                raise ValueError('Завелика відповідь')
            rows = json.loads(raw)['data']
            if not isinstance(rows, list) or len(rows) != len(batch):
                raise ValueError('Кількість відповідей не збігається із запитом')
            verified = {}
            for ids, row in zip(batch, rows):
                if not isinstance(row, dict) or str(row.get('deviceId', '')).upper() != ids[0]:
                    raise ValueError('Сервіс не підтвердив ідентифікатор пристрою')
                returned = row.get('hardwareId')
                if not isinstance(returned, list) or {str(x).upper() for x in returned} != set(ids):
                    raise ValueError('Сервіс не підтвердив перелік Hardware ID')
                drivers = row.get('drivers')
                if not isinstance(drivers, list):
                    raise ValueError('Немає списку драйверів')
                links = []
                for driver in drivers:
                    if not isinstance(driver, dict) or not isinstance(driver.get('rank'), (int, float)) or driver['rank'] <= 0:
                        continue
                    path = driver.get('link')
                    if not isinstance(path, str) or not path.startswith('/') or path.startswith('//'):
                        continue
                    decoded = unquote(path)
                    if any(x in decoded for x in ('\\', '?', '#', '\0')) or '..' in decoded.split('/'):
                        continue
                    url = BASE + path
                    if catalog.allowed(url, True) and url not in links:
                        links.append(url)
                for instance in queries[ids]:
                    verified[instance] = (ids[0], links)
            results.update(verified)
        except HTTPError as error:
            error.close()
            return results, f'HTTP {error.code}'
        except (ValueError, KeyError, TypeError, OSError) as error:
            return results, str(error)[:180]
    return results, ''
