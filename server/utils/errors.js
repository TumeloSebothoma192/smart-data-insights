// Unexpected failures: log the details for us, send the browser a plain message. Raw error text
// (SQL errors, file paths, stack hints) tells an attacker how the server is built.
exports.serverError = (res, e) => {
  console.error(e);
  res.status(500).json({ success: false, message: 'Something went wrong on our side. Please try again.' });
};
