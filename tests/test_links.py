import pytest

from media_dl.links import LinkError, pick, tidy


def test_a_youtube_link_in_any_of_its_forms_is_one_video():
    want = ("youtube", "https://www.youtube.com/watch?v=EeYQtAfxW8k")
    for link in (
        "https://www.youtube.com/watch?v=EeYQtAfxW8k",
        "https://youtu.be/EeYQtAfxW8k?si=abc",
        "https://m.youtube.com/watch?v=EeYQtAfxW8k&t=30s",
        "https://www.youtube.com/watch?v=EeYQtAfxW8k&list=PL123&index=2",  # one video of a playlist: that video
        "https://www.youtube.com/shorts/EeYQtAfxW8k",
        "https://music.youtube.com/watch?v=EeYQtAfxW8k",
    ):
        assert tidy(link) == want


def test_a_bilibili_page_in_any_language_of_the_site_and_its_part():
    assert tidy("https://www.bilibili.com/zh-Hans/video/BV1S7BiYDEuC/?spm_id_from=333") == ("bilibili", "https://www.bilibili.com/video/BV1S7BiYDEuC/")
    assert tidy("https://m.bilibili.com/video/BV1S7BiYDEuC?p=3&share=x") == ("bilibili", "https://www.bilibili.com/video/BV1S7BiYDEuC/?p=3")
    assert tidy("https://www.bilibili.com/bangumi/play/ep123456?from=x") == ("bilibili", "https://www.bilibili.com/bangumi/play/ep123456")


def test_a_share_link_is_followed_once_and_what_it_leads_to_is_checked_like_any_link():
    assert tidy("https://b23.tv/AbC123", follow=lambda u: "https://www.bilibili.com/video/BV1S7BiYDEuC?p=2") == ("bilibili", "https://www.bilibili.com/video/BV1S7BiYDEuC/?p=2")
    with pytest.raises(LinkError):
        tidy("https://b23.tv/AbC123", follow=lambda u: "https://evil.example/video/BV1S7BiYDEuC")
    with pytest.raises(LinkError):
        tidy("https://b23.tv/AbC123", follow=lambda u: "https://b23.tv/again")


@pytest.mark.parametrize(
    "link",
    [
        "https://www.youtube.com/playlist?list=PL123",  # a whole playlist
        "https://www.youtube.com/@somebody",
        "https://space.bilibili.com/123",
        "https://www.bilibili.com/",
        "https://vimeo.com/123",  # another site
        "http://127.0.0.1:8100/",  # and never this machine or the home network
        "http://192.168.1.1/video/BV1S7BiYDEuC",
        "file:///etc/passwd",
        "https://www.youtube.com.evil.example/watch?v=EeYQtAfxW8k",
        "https://www.youtube.com/watch?v=../../x",
    ],
)
def test_nothing_else_is_taken(link):
    with pytest.raises(LinkError):
        tidy(link)


def test_the_links_are_picked_out_of_what_was_pasted():
    assert pick("【米莱狄5秒公式法，打爆所有中路！】 https://b23.tv/AbC123，快来看") == ["https://b23.tv/AbC123"]
    assert pick("https://youtu.be/EeYQtAfxW8k\nhttps://youtu.be/XVH8Wb1CEn8\nhttps://youtu.be/EeYQtAfxW8k") == ["https://youtu.be/EeYQtAfxW8k", "https://youtu.be/XVH8Wb1CEn8"]
    assert pick("youtube.com/watch?v=EeYQtAfxW8k") == ["https://youtube.com/watch?v=EeYQtAfxW8k"]
    assert pick("没有链接") == []
