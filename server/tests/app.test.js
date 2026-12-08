const request = require('supertest');
const app = require('../src/app');
const mlService = require('../src/services/mlService');

describe('Server API Endpoints', () => {
  afterEach(() => {
    jest.restoreAllMocks();
  });

  test('GET /health returns 200 with service status', async () => {
    const res = await request(app).get('/health');
    expect(res.status).toBe(200);
    expect(res.body.success).toBe(true);
    expect(res.body.data.status).toBe('HEALTHY');
    expect(res.body.data.service).toBe('cybershield-server');
  });

  test('GET /api/v1/health returns healthy payload', async () => {
    const res = await request(app).get('/api/v1/health');
    expect(res.status).toBe(200);
    expect(res.body.success).toBe(true);
  });

  test('Unmapped route returns 404 error envelope', async () => {
    const res = await request(app).get('/api/v1/nonexistent');
    expect(res.status).toBe(404);
    expect(res.body.success).toBe(false);
    expect(res.body.error.code).toBe('RESOURCE_NOT_FOUND');
  });

  test('POST /api/v1/auth/register fails with 400 when missing required fields', async () => {
    const res = await request(app).post('/api/v1/auth/register').send({});
    expect(res.status).toBe(400);
    expect(res.body.success).toBe(false);
    expect(res.body.error.code).toBe('VALIDATION_ERROR');
  });

  test('POST /api/v1/threat-analysis/url proxies URL analysis to the ML service', async () => {
    const analysis = {
      inputType: 'URL',
      prediction: { label: 'MALICIOUS_URL', confidence: 0.9, riskScore: 90 },
      probabilities: { MALICIOUS_URL: 0.9, LEGITIMATE: 0.1 },
      indicators: [],
      recommendation: 'Review manually',
    };
    const analyzeUrl = jest.spyOn(mlService, 'analyzeUrl').mockResolvedValue(analysis);

    const res = await request(app)
      .post('/api/v1/threat-analysis/url')
      .send({ url: 'https://example.test/login' });

    expect(res.status).toBe(200);
    expect(res.body.success).toBe(true);
    expect(res.body.data).toEqual(analysis);
    expect(analyzeUrl).toHaveBeenCalledWith('https://example.test/login');
  });

  test('POST /api/v1/threat-analysis/url rejects missing URL', async () => {
    const res = await request(app).post('/api/v1/threat-analysis/url').send({});
    expect(res.status).toBe(400);
    expect(res.body.success).toBe(false);
    expect(res.body.error.code).toBe('VALIDATION_ERROR');
  });
});
