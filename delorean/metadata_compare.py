"""Metadata-only preliminary comparison. Never grants installation permission."""
import engine
import driver_status

def verdict(device, meta):
    offered=engine.version_tuple(meta.get('version'))
    current=engine.version_tuple(device.get('Version'))
    if not offered:
        return 'unknown', 'Версія пакета відсутня або некоректна; потрібна ручна перевірка'
    if engine.RISK.search(device.get('Name') or ''):
        return 'unknown', 'Критичний пристрій; автоматичне оновлення заборонено'
    if device.get('Code')==28:
        return 'missing', 'Драйвер відсутній; каталог пропонує пакет, INF/CAT ще не перевірено'
    if not engine.dp_update_allowed(device):
        return 'unknown', 'Клас, стан або встановлена версія потребують ручної перевірки'
    if driver_status.same_vendor(device.get('Provider'),meta.get('provider')):
        if offered>current:
            return 'newer', 'Новіша версія за метаданими; сумісність і підпис перевіряються після вибору'
        return 'not_newer', 'Версія в каталозі така сама або старіша; ZIP не потрібен'
    if driver_status.generic_driver(device) and meta.get('provider'):
        return 'vendor', 'Можлива заміна стандартного драйвера Microsoft; номери не порівнюються, потрібен рейтинг Windows'
    return 'unknown', 'Різні або невідомі виробники; числове порівняння ненадійне'
