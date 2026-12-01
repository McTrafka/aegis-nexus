import { describe, expect, it } from 'vitest';
import type { ComponentRead, DependencyRead, ModelRead } from '../api/types';
import { assetPassport, assetTypeLabel, assetsWord, infraSummary, modelTitle, pickAsset, pickModel, publishedModels } from './infrastructureView';

const T0 = '2026-11-04T08:00:00Z';
const model = (id: string, name: string, status: string, v: number) =>
  ({ id, organization_id: 'o', version_no: v, status, name, description: null, checksum: null, created_by: 'u', created_at: T0, updated_at: T0, published_at: null, archived_at: null }) as unknown as ModelRead;
const comp = (id: string, name: string, type: string, criticality: ComponentRead['criticality'], capacity: string | null = null) =>
  ({ id, model_id: 'm', external_key: id, name, component_type: type, criticality, capacity, created_at: T0, updated_at: T0 }) as ComponentRead;
const dep = (id: string, provider_id: string, dependent_id: string, dependency_type: DependencyRead['dependency_type'] = 'hard') =>
  ({ id, model_id: 'm', provider_id, dependent_id, dependency_type, weight: '0.8', propagation_probability: null, delay_steps: 1, created_at: T0, updated_at: T0 }) as DependencyRead;

const C = [comp('fw', 'Межсетевой экран', 'firewall', 'critical'), comp('ad', 'Active Directory', 'identity', 'critical'), comp('erp', 'ERP', 'application', 'high'), comp('mail', 'Почта', 'mail gateway', 'medium'), comp('db', 'База данных', 'database', 'critical', '500')];
const D = [dep('1', 'fw', 'ad', 'control'), dep('2', 'ad', 'erp', 'control'), dep('3', 'ad', 'mail', 'soft'), dep('4', 'db', 'erp', 'data')];
const byId = new Map(C.map((c) => [c.id, c] as const));

describe('модели', () => {
  const list = [model('d', 'Core', 'draft', 4), model('a2', 'Core', 'published', 3), model('a1', 'Core', 'published', 2), model('x', 'Архив', 'archived', 1), model('b', 'Branch', 'published', 1)];
  it('только опубликованные, по названию и новые версии первыми', () => {
    expect(publishedModels(list).map((m) => m.id)).toEqual(['b', 'a2', 'a1']);
  });
  it('запрошенная опубликованная модель, иначе первая; черновик по адресу не открывается', () => {
    const pub = publishedModels(list);
    expect(pickModel(pub, 'a1')?.id).toBe('a1');
    expect(pickModel(pub, 'd')?.id).toBe('b');
    expect(pickModel(pub, null)?.id).toBe('b');
    expect(pickModel([], 'a1')).toBeUndefined();
    expect(modelTitle(list[1])).toBe('Core · v3');
  });
});

describe('сводка', () => {
  it('активы, критические и связи', () => {
    expect(infraSummary(C, D)).toEqual({ assets: 5, critical: 3, links: 4, partialAssets: false, partialLinks: false });
  });
  it('неполная загрузка: общее число с сервера, отметка частичности', () => {
    const s = infraSummary(C, D, { components: 1200, dependencies: 450 });
    expect(s).toMatchObject({ assets: 1200, links: 450, partialAssets: true, partialLinks: true, critical: 3 });
  });
  it('пустая модель', () => {
    expect(infraSummary([], [])).toEqual({ assets: 0, critical: 0, links: 0, partialAssets: false, partialLinks: false });
  });
});

describe('паспорт актива', () => {
  it('прямые связи с понятным видом связи и все последствия отказа', () => {
    const p = assetPassport(C[0], D, byId);
    expect(p).toMatchObject({ name: 'Межсетевой экран', type: 'Межсетевой экран', criticality: 'критический', critical: true });
    expect(p.dependsOn).toEqual([]);
    expect(p.dependents).toEqual([{ name: 'Active Directory', id: 'ad', relation: 'управление и доступ' }]);
    expect(p.impacted).toEqual(['Почта', 'Active Directory', 'ERP']);
    expect(p.impactText).toBe('Потенциально затрагиваемых активов: 3. По связям зависимостей, без учёта вероятностей и сценария: Почта, Active Directory, ERP.');
  });
  it('актив без зависимых — отказ не распространяется', () => {
    const p = assetPassport(C[2], D, byId);
    expect(p.dependsOn.map((x) => [x.name, x.relation])).toEqual([['Active Directory', 'управление и доступ'], ['База данных', 'получает данные']]);
    expect(p.impacted).toEqual([]);
    expect(p.impactText).toContain('не распространяется');
  });
  it('связь с активом вне загруженной части — без UUID', () => {
    const p = assetPassport(C[3], [...D, dep('5', 'mail', 'zzzz-unknown')], byId);
    expect(p.dependents).toEqual([{ name: 'Актив вне загруженной части модели', id: null, relation: 'без него не работает' }]);
    expect(p.impactText).toContain('Названия 1 из них нет в загруженной части модели');
    expect(JSON.stringify(p)).not.toContain('zzzz-unknown');
  });
  it('ёмкость показывается, если есть', () => {
    expect(assetPassport(C[4], D, byId).capacity).toBe('500');
  });
});

describe('выбор актива и подписи', () => {
  it('по умолчанию — критический с наибольшими последствиями; запрошенный — если есть', () => {
    expect(pickAsset(C, D, null)?.id).toBe('fw');
    expect(pickAsset(C, D, 'erp')?.id).toBe('erp');
    expect(pickAsset(C, D, 'missing')?.id).toBe('fw');
    expect(pickAsset([], [], null)).toBeNull();
  });
  it('тип актива по-русски, неизвестный — как есть', () => {
    expect(assetTypeLabel('firewall')).toBe('Межсетевой экран');
    expect(assetTypeLabel('identity')).toBe('Учётные записи и доступ');
    expect(assetTypeLabel('backup storage')).toBe('Резервное копирование');
    expect(assetTypeLabel('quantum-widget')).toBe('quantum-widget');
  });
  it('типы демо-контура тоже по-русски', () => {
    const cases: Array<[string, string]> = [
      ['hypervisor', 'Виртуализация'],
      ['load_balancer', 'Балансировщик нагрузки'],
      ['waf', 'Защита веб-приложений'],
      ['vpn_gateway', 'VPN'],
      ['dns', 'DNS'],
      ['ntp', 'Служба времени'],
      ['pki', 'Удостоверяющий центр'],
      ['siem', 'Мониторинг безопасности'],
      ['message_bus', 'Интеграционная шина'],
      ['power', 'Электропитание'],
      ['external_service', 'Внешний сервис'],
      ['web_application', 'Приложение'],
      ['gateway', 'Шлюз'],
    ];
    for (const [type, label] of cases) expect(assetTypeLabel(type)).toBe(label);
  });
  it('склонение', () => {
    expect([1, 2, 5, 11, 21, 22].map(assetsWord)).toEqual(['1 актив', '2 актива', '5 активов', '11 активов', '21 актив', '22 актива']);
  });
});
