require('dotenv').config();
const express=require('express'); const cors=require('cors'); const helmet=require('helmet'); const morgan=require('morgan'); const rateLimit=require('express-rate-limit'); const path=require('path'); const {connectDB}=require('./config/database');
const app=express(); const PORT=process.env.PORT||5000;
app.use(helmet({crossOriginResourcePolicy:{policy:'cross-origin'}}));
app.set('trust proxy',1); // behind Render's proxy: rate-limit by the real client IP
const origins=(process.env.CLIENT_URL||'http://localhost:3000').split(',').map(s=>s.trim().replace(/\/$/,''));
app.use(cors({origin:origins,credentials:true}));
app.use('/api/', rateLimit({windowMs:15*60*1000,max:300}));
app.use(express.json({limit:'50mb'})); app.use(express.urlencoded({extended:true,limit:'50mb'})); app.use(morgan('dev'));
// Uploaded datasets are private: they are only read by the API for their owner, never served statically.
app.use('/api/auth', require('./routes/auth')); app.use('/api/datasets', require('./routes/datasets')); app.use('/api/analysis', require('./routes/analysis')); app.use('/api/ml', require('./routes/ml')); app.use('/api/insights', require('./routes/insights'));
app.get('/api/health',(req,res)=>res.json({status:'ok',service:'Smart Data Insights API',timestamp:new Date().toISOString()}));
// Keep-warm target: answers at once and wakes the Python service in the background (free hosting sleeps both).
app.get('/api/health/wake',(req,res)=>{require('./config/python').warmUp();res.json({status:'ok',waking:'ml'});});
// Upload problems (wrong type, too large) are the client's fault: answer 400, not 500.
app.use((err,req,res,next)=>{const multer=require('multer');const isUpload=err instanceof multer.MulterError||/Only CSV, Excel, and JSON/.test(err.message||'');res.status(isUpload?400:(err.status||500)).json({success:false,message:err.message||'Internal Server Error'});});
connectDB().then(()=>app.listen(PORT,()=>console.log(`Smart Data Insights API running on http://localhost:${PORT}`)));
