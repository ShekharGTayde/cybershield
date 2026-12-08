const mlService = require('../services/mlService');
const { sendSuccess } = require('../utils/response');

async function analyzeUrl(req, res, next) {
  try {
    const result = await mlService.analyzeUrl(req.body.url);
    return sendSuccess(res, result);
  } catch (error) {
    return next(error);
  }
}

module.exports = { analyzeUrl };
