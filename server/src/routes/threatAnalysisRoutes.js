const express = require('express');
const { body } = require('express-validator');
const threatAnalysisController = require('../controllers/threatAnalysisController');
const { mlRateLimiter } = require('../middleware/rateLimiter');
const validate = require('../middleware/validate');

const router = express.Router();

router.post(
  '/url',
  mlRateLimiter,
  body('url')
    .isString().withMessage('URL must be a string')
    .trim()
    .isLength({ min: 3, max: 8192 }).withMessage('URL must be between 3 and 8192 characters'),
  validate,
  threatAnalysisController.analyzeUrl
);

module.exports = router;
