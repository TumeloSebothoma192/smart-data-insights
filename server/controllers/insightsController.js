const {serverError}=require('../utils/errors');
const py=require('../config/python'); const Dataset=require('../models/Dataset');
// Pass the Python service's own message and 4xx status through instead of a generic 500.
const pyError=(res,e,prefix)=>{const status=e.response?.status;const detail=e.response?.data?.detail;res.status(status&&status<500?status:500).json({success:false,message:detail?String(detail):prefix+e.message});};

exports.generateInsights=async(req,res)=>{try{const dataset=await Dataset.findForUser(req.params.datasetId,req.user._id);if(!dataset)return res.status(404).json({success:false,message:'Dataset not found'});if(!dataset.analysis)return res.status(400).json({success:false,message:'Process dataset first'});const pyRes=await py.post(`/api/insights`,{analysis:dataset.analysis,dataset_name:dataset.name},{timeout:60000});await Dataset.saveInsights(dataset._id,req.user._id,pyRes.data);res.json({success:true,insights:pyRes.data});}catch(e){pyError(res,e,'Insights failed: ');}};
exports.getInsights=async(req,res)=>{try{const dataset=await Dataset.findForUser(req.params.datasetId,req.user._id);if(!dataset)return res.status(404).json({success:false,message:'Dataset not found'});res.json({success:true,insights:dataset.insights});}catch(e){serverError(res,e);}};
