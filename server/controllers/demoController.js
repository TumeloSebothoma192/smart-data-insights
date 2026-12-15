const crypto = require('crypto');
const fs = require('fs');
const path = require('path');
const jwt = require('jsonwebtoken');
const { query } = require('../config/database');
const User = require('../models/User');
const Dataset = require('../models/Dataset');
const JWT_SECRET = require('../config/jwt');

/**
 * One-click demo. Each visitor gets their OWN throwaway account (so whatever they
 * upload stays private to them), already holding the sample dataset so they can
 * analyse, train and predict straight away. Demo accounts use the reserved
 * demo.sdi.local domain and are deleted after DEMO_TTL_HOURS; deleting a user
 * cascades to their datasets and models.
 */
const DEMO_DOMAIN = 'demo.sdi.local';
const DEMO_TTL_HOURS = Number(process.env.DEMO_TTL_HOURS || 24);
const SAMPLE = path.join(__dirname, '..', 'demo', 'sample_students.csv');

async function deleteExpiredDemos() {
  await query(
    `DELETE FROM users WHERE email LIKE $1 AND created_at < now() - make_interval(hours => $2)`,
    [`%@${DEMO_DOMAIN}`, DEMO_TTL_HOURS],
  );
}

exports.isDemoEmail = (email) => String(email || '').toLowerCase().endsWith(`@${DEMO_DOMAIN}`);

exports.demoLogin = async (req, res) => {
  if (process.env.DEMO_LOGIN === 'off') return res.status(404).json({ success: false, message: 'Not found' });
  try {
    deleteExpiredDemos().catch(() => {}); // housekeeping; never blocks the visitor
    const id = crypto.randomBytes(6).toString('hex');
    const user = await User.create({
      name: 'Demo visitor',
      email: `visitor-${id}@${DEMO_DOMAIN}`,
      password: crypto.randomBytes(24).toString('hex'), // never shown; the account is reached only through this token
    });
    const data = fs.readFileSync(SAMPLE);
    const dataset = await Dataset.create({
      userId: user._id, name: 'Sample: student results (synthetic, 400 learners)', originalName: 'sample_students.csv',
      fileType: 'csv', fileData: data, fileSize: data.length, tags: ['sample', 'demo'],
    });
    const token = jwt.sign({ id: user._id }, JWT_SECRET, { expiresIn: `${DEMO_TTL_HOURS}h` });
    res.status(201).json({ success: true, token, user: { ...user, demo: true }, datasetId: dataset._id });
  } catch (e) {
    res.status(500).json({ success: false, message: 'Could not start the demo. Please try again.' });
  }
};
