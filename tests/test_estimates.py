# Copyright 2026 YUZUKI. Licensed under the Apache License, Version 2.0.
# SPDX-License-Identifier: Apache-2.0
import pytest
from test_agent import config
from yuzu_agent.estimates import estimate


def args(**changes):
    return {'reference_project_id':'p','duration_s':60,'quality':'fast','aspect':'9:16','lipsync':True,**changes}


def project():
    return {'params':{'quality':'fast','aspect':'9:16','lipsync':True},
        'scenes':[{'status':'done','start':0,'end':5,'elapsed_s':50},
                  {'status':'done','start':5,'end':10,'elapsed_s':100},
                  {'status':'failed','start':10,'end':15,'elapsed_s':10000}]}


def test_empirical_time_and_final_size(config):
    p=project();outputs=config.studio_root/'outputs';outputs.mkdir(parents=True)
    (outputs/'test.mp4').write_bytes(b'x'*1000)
    p['output']={'url':'/outputs/test.mp4','duration_s':10}
    result=estimate(config,p,args())
    assert result['render_estimate_s']=={'median':900,'observed_rate_min':600,'observed_rate_max':1200}
    assert result['sample_scene_count']==2
    assert result['final_video_estimate_bytes']==6000


def test_mismatched_settings_have_no_estimate(config):
    result=estimate(config,project(),args(quality='high'))
    assert not result['settings_match']
    assert result['render_estimate_s'] is None
    assert result['final_video_estimate_bytes'] is None


def test_missing_history_is_unknown(config):
    p=project();p['scenes']=[]
    assert estimate(config,p,args())['render_estimate_s'] is None


def test_output_path_cannot_escape(config):
    p=project();p['output']={'url':'/outputs/../../secret.mp4','duration_s':10}
    assert estimate(config,p,args())['final_video_estimate_bytes'] is None


@pytest.mark.parametrize('duration',[0,-1,float('nan'),float('inf'),3601])
def test_invalid_duration(config,duration):
    with pytest.raises(ValueError):estimate(config,project(),args(duration_s=duration))
