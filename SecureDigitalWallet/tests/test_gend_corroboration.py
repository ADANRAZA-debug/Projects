from forensic_engine.detector_spec import corroborated_gend_score, reviewed_gend_score, deepguard_corroborated_score


def test_gen_d_promotion_requires_both_tight_views_and_all_dino_views():
    clip = [78, 83, 42, 33, 28, 12]
    dino = [95, 96, 86, 89, 95, 94]
    assert corroborated_gend_score(45, clip, dino) == 78
    assert corroborated_gend_score(45, [74, *clip[1:]], dino) == 45
    assert corroborated_gend_score(45, clip, [84, *dino[1:]]) == 45
    assert corroborated_gend_score(39, clip, dino) == 39


def test_gen_d_preserves_existing_alerts_and_unscored_inputs():
    assert corroborated_gend_score(66, [78, 83], [15] * 6) == 66
    assert corroborated_gend_score(45, [78, 83], None) == 45
    assert corroborated_gend_score(None, None, None) is None


def test_grace_promotion_requires_four_supporting_clip_views():
    clip = [58, 62, 56, 58, 19, 26]
    assert reviewed_gend_score(45, clip, [17] * 6, 1.12) >= 75
    assert reviewed_gend_score(45, [54, *clip[1:]], [17] * 6, 1.12) == 45
    assert reviewed_gend_score(45, clip, [17] * 6, 1.0) == 45


def test_dino_disagreement_only_clears_moderate_clip_alerts_with_a_low_wide_view():
    clip = [77, 86, 75, 83, 55, 68]
    assert reviewed_gend_score(75, clip, [24] * 6, 1.04) == 55
    assert reviewed_gend_score(75, clip, [25] * 6, 1.04) == 75
    assert reviewed_gend_score(80, clip, [24] * 6, 1.04) == 80
    assert reviewed_gend_score(75, [*clip[:4], 67, 68], [24] * 6, 1.04) == 67
    assert reviewed_gend_score(None, None, None, 1.12) is None


def test_localized_deepguard_requires_support_from_other_models():
    clip = [54.7, 48.35, 28.87, 42.24, 15.96, 21.6]
    dino = [2] * 6
    assert deepguard_corroborated_score(33.76, clip, dino, .42, [16.88, 99.54]) >= 59
    assert deepguard_corroborated_score(33.76, clip, dino, .35, [16.88, 99.54]) == 33.76
    assert deepguard_corroborated_score(33.76, clip, dino, .42, [4.99, 99.54]) == 33.76
    assert deepguard_corroborated_score(33.76, clip, dino, .42, [16.88, 98.99]) == 33.76
    assert deepguard_corroborated_score(33.76, [34, *clip[1:]], dino, .42, [16.88, 99.54]) == 33.76
    assert deepguard_corroborated_score(91, clip, dino, .42, None) == 91


def test_medium_crops_need_stronger_grace_support_in_the_new_policy():
    clip = [21, 47, 39, 39, 27, 52]
    dino = [9] * 6
    deepguard = [25, 99.99]
    assert deepguard_corroborated_score(36.8, clip, dino, 2.43, deepguard) == 36.8
    assert deepguard_corroborated_score(36.8, clip, dino, 2.43, deepguard, context_review=True) > 90
    assert deepguard_corroborated_score(36.8, clip, dino, 2.1, deepguard, context_review=True) == 36.8
    assert deepguard_corroborated_score(36.8, [21, 47, 39, 34, 27, 52], dino, 2.43, deepguard,
                                        context_review=True) == 36.8


def test_view_agreement_clears_direct_alerts_with_fewer_than_three_strong_views():
    clip = [75] * 6
    assert deepguard_corroborated_score(75, clip, [91, 85, 79, 20, 30, 40], 1.1, None,
                                        require_view_consensus=True) < 59
    assert deepguard_corroborated_score(75, clip, [91, 85, 80, 20, 30, 40], 1.1, None,
                                        require_view_consensus=True) == 75
    assert deepguard_corroborated_score(75, clip, None, 1.1, None, require_view_consensus=True) == 75
    assert deepguard_corroborated_score(36.8, [21, 47, 39, 39, 27, 52], [9] * 6, 2.43, [25, 99.99],
                                        context_review=True, require_view_consensus=True) > 90


def test_paired_local_support_and_disagreement():
    def review(clip, dino, grace):
        return deepguard_corroborated_score(75, clip, dino, grace, None, context_review=True, paired_review=True)
    assert review([70]*6, [80, 80, 96, 88, 81, 60], -0.1) < 59
    assert review([70]*6, [85, 85, 0, 0, 0, 0], -1) == 75
    assert review([70]*6, [0, 0, 90, 90, 0, 0], None) == 75
    assert review([90, 80, 70, 70, 70, 70], [10]*6, 0.1) == 70
    assert review([70, 80, 90, 92, 80, 80], [30]*6, 2.5) == 75
    assert deepguard_corroborated_score(None, None, None, None, None, paired_review=True) is None

